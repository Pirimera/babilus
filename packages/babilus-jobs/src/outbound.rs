//! Tenant-supplied callback and media destinations. A check at admission is
//! repeated on each actual fetch. The vetted addresses are the only possible
//! DNS answers for that request, so TLS and HTTP keep the original authority.
use reqwest::{
    Client, RequestBuilder, Url,
    dns::{Addrs, Name, Resolve, Resolving},
};
use std::{
    collections::HashSet,
    net::{IpAddr, SocketAddr},
    sync::Arc,
    time::Duration,
};
use tokio::{net::lookup_host, time::timeout};

/// A reason code only. Parsing failures, URLs and signed queries never propagate.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Blocked {
    Scheme,
    Host,
    Authority,
    Credentials,
    Invalid,
    Forbidden,
    NoPublicAddress,
    Unresolved,
    Configuration,
    Transport,
}

pub struct Policy(Mode);

enum Mode {
    Isolated {
        media: Option<String>,
        receiver: Option<Url>,
    },
    Service {
        trusted: HashSet<String>,
    },
}

impl Policy {
    pub fn isolated(
        worker_port: u16,
        media_enabled: bool,
        receiver_port: Option<u16>,
    ) -> Result<Self, Blocked> {
        if worker_port < 32768 || receiver_port.is_some_and(|p| p < 32768) {
            return Err(Blocked::Configuration);
        }
        let media = media_enabled.then(|| format!("http://127.0.0.1:{worker_port}/media/"));
        let receiver = receiver_port
            .map(|p| Url::parse(&format!("http://127.0.0.1:{p}")))
            .transpose()
            .map_err(|_| Blocked::Configuration)?;
        Ok(Self(Mode::Isolated { media, receiver }))
    }

    /// The private-network exception is an exact operator-specified host.
    /// Do not honor a global private-network bypass in the service runtime.
    pub fn service(allowed_hosts: &str) -> Result<Self, Blocked> {
        let mut trusted = HashSet::new();
        for host in allowed_hosts
            .split(',')
            .map(str::trim)
            .filter(|s| !s.is_empty())
        {
            if let Ok(ip) = host.parse::<IpAddr>() {
                trusted.insert(ip.to_string());
                continue;
            }
            let host = host.to_ascii_lowercase();
            let url = parse(&format!("https://{host}/")).map_err(|_| Blocked::Configuration)?;
            let canonical = url.host_str().ok_or(Blocked::Configuration)?;
            if host != canonical || host.contains('*') || host == "." {
                return Err(Blocked::Configuration);
            }
            trusted.insert(canonical.trim_matches(['[', ']']).to_owned());
        }
        Ok(Self(Mode::Service { trusted }))
    }

    // Explicit fixture hosts are accepted for queue tests without DNS calls.
    // A consumer can only remap receiver.invalid to its own loopback listener.
    pub async fn validate_callback(&self, raw: &str) -> Result<(), Blocked> {
        match &self.0 {
            Mode::Service { trusted } => {
                resolve(parse(raw)?, trusted).await?;
            }
            Mode::Isolated { .. } => {
                fixture_callback(raw)?;
            }
        }
        Ok(())
    }

    pub async fn validate_input(&self, raw: &str) -> Result<(), Blocked> {
        if let Mode::Isolated { .. } = &self.0
            && parse(raw)?.domain() == Some("media.invalid")
        {
            return Ok(());
        }
        self.validate_media(raw).await.map(|_| ())
    }

    pub async fn validate_media(&self, raw: &str) -> Result<Url, Blocked> {
        Ok(self.media(parse(raw)?).await?.url)
    }

    async fn media(&self, url: Url) -> Result<Target, Blocked> {
        match &self.0 {
            Mode::Service { trusted } => resolve(url, trusted).await,
            Mode::Isolated { media, .. } => {
                if let Some(path) = media
                    .as_ref()
                    .and_then(|prefix| url.as_str().strip_prefix(prefix))
                    && !path.is_empty()
                    && path
                        .bytes()
                        .all(|c| c.is_ascii_alphanumeric() || b"._-".contains(&c))
                {
                    return Ok(Target { url, pin: None });
                }
                let host = hostname(&url)?;
                Err(if host.parse::<IpAddr>().is_ok() {
                    Blocked::Forbidden
                } else if host == "localhost" {
                    Blocked::NoPublicAddress
                } else {
                    Blocked::Unresolved
                })
            }
        }
    }

    pub async fn get_media(&self, url: &Url) -> Result<RequestBuilder, Blocked> {
        // The URL may have originated in a redirect, even with a different scheme.
        let target = self.media(parse(url.as_str())?).await?;
        target.request(reqwest::Method::GET)
    }

    pub(crate) async fn post_callback(&self, raw: &str) -> Result<RequestBuilder, Blocked> {
        let target = match &self.0 {
            Mode::Service { trusted } => resolve(parse(raw)?, trusted).await?,
            Mode::Isolated { receiver, .. } => {
                let source = fixture_callback(raw)?;
                let mut url = receiver.clone().ok_or(Blocked::Configuration)?;
                // Never interpret a path beginning with "//" as a new host.
                url.set_path(source.path());
                url.set_query(source.query());
                Target { url, pin: None }
            }
        };
        target.request(reqwest::Method::POST)
    }
}

fn fixture_callback(raw: &str) -> Result<Url, Blocked> {
    let suffix = raw
        .strip_prefix("https://receiver.invalid")
        .ok_or(Blocked::Forbidden)?;
    if !(suffix.is_empty() || suffix.starts_with(['/', '?']))
        || suffix.contains(['#', '\\'])
        || suffix.chars().any(|c| c.is_control() || c.is_whitespace())
    {
        return Err(Blocked::Forbidden);
    }
    parse(raw)
}

fn parse(raw: &str) -> Result<Url, Blocked> {
    let (scheme, rest) = raw.split_once(':').ok_or(Blocked::Scheme)?;
    if !scheme.eq_ignore_ascii_case("http") && !scheme.eq_ignore_ascii_case("https") {
        return Err(Blocked::Scheme);
    }
    let authority = rest
        .strip_prefix("//")
        .and_then(|s| s.split(['/', '?', '#']).next())
        .filter(|s| !s.is_empty())
        .ok_or(Blocked::Host)?;
    if authority.contains('@') {
        return Err(Blocked::Credentials);
    }
    if raw.contains('\\')
        || raw.chars().any(char::is_control)
        || authority.chars().any(char::is_whitespace)
    {
        return Err(Blocked::Authority);
    }
    let url = Url::parse(raw).map_err(|_| Blocked::Invalid)?;
    if !url.username().is_empty() || url.password().is_some() {
        return Err(Blocked::Credentials);
    }
    if url.port() == Some(0) {
        return Err(Blocked::Authority);
    }
    hostname(&url)?;
    Ok(url)
}

fn hostname(url: &Url) -> Result<&str, Blocked> {
    let value = url
        .host_str()
        .ok_or(Blocked::Host)?
        .trim_matches(['[', ']']);
    if value.is_empty() {
        return Err(Blocked::Host);
    }
    Ok(value)
}

fn routable(ip: IpAddr) -> bool {
    // Only global unicast. Reject private, link-local, shared, documentation,
    // benchmark, multicast and reserved space, including IPv6 transition routes.
    match ip {
        IpAddr::V4(v4) => !matches!(
            v4.octets(),
            [0 | 10 | 127 | 224..=255, ..]
                | [100, 64..=127, ..]
                | [169, 254, ..]
                | [172, 16..=31, ..]
                | [192, 0, 0 | 2, _]
                | [192, 88, 99, _]
                | [192, 168, ..]
                | [198, 18 | 19, ..]
                | [198, 51, 100, _]
                | [203, 0, 113, _]
        ),
        IpAddr::V6(v6) => {
            if let Some(v4) = v6.to_ipv4_mapped() {
                return routable(IpAddr::V4(v4));
            }
            let [first, second, ..] = v6.segments();
            (0x2000..=0x3fff).contains(&first)
                && !matches!(
                    (first, second),
                    (0x2001, 0..=0x01ff | 0x0db8) | (0x2002, _) | (0x3fff, 0..=0x0fff)
                )
        }
    }
}

struct Pin {
    host: String,
    addresses: Vec<SocketAddr>,
}

impl Resolve for Pin {
    fn resolve(&self, name: Name) -> Resolving {
        let addresses = if name.as_str().eq_ignore_ascii_case(&self.host) {
            self.addresses.clone()
        } else {
            Vec::new()
        };
        // No system fallback on a mismatch.
        Box::pin(async move { Ok(Box::new(addresses.into_iter()) as Addrs) })
    }
}

struct Target {
    url: Url,
    pin: Option<Pin>,
}

impl Target {
    fn request(self, method: reqwest::Method) -> Result<RequestBuilder, Blocked> {
        let mut builder = Client::builder()
            .no_proxy()
            .redirect(reqwest::redirect::Policy::none())
            .connect_timeout(Duration::from_secs(5))
            .timeout(Duration::from_secs(15));
        if let Some(pin) = self.pin {
            builder = builder.dns_resolver(Arc::new(pin));
        }
        let client = builder.build().map_err(|_| Blocked::Transport)?;
        Ok(client.request(method, self.url))
    }
}

async fn resolve(url: Url, trusted: &HashSet<String>) -> Result<Target, Blocked> {
    let host = hostname(&url)?;
    let trusted = trusted.contains(host);
    if let Ok(ip) = host.parse::<IpAddr>() {
        if !trusted && !routable(ip) {
            return Err(Blocked::Forbidden);
        }
        return Ok(Target { url, pin: None });
    }
    let port = url.port_or_known_default().ok_or(Blocked::Authority)?;
    let answers = timeout(Duration::from_secs(3), lookup_host((host, port)))
        .await
        .map_err(|_| Blocked::Unresolved)?
        .map_err(|_| Blocked::Unresolved)?;
    let pin = pin(host, answers, trusted)?;
    Ok(Target {
        url,
        pin: Some(pin),
    })
}

fn pin(
    host: &str,
    answers: impl Iterator<Item = SocketAddr>,
    trusted: bool,
) -> Result<Pin, Blocked> {
    let addresses: Vec<_> = answers
        .filter(|addr| trusted || routable(addr.ip()))
        .take(16)
        .collect();
    if addresses.is_empty() {
        return Err(Blocked::NoPublicAddress);
    }
    Ok(Pin {
        host: host.to_owned(),
        addresses,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use tokio::{
        io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
        net::TcpListener,
    };

    #[tokio::test]
    async fn isolated_receiver_has_one_origin_and_no_authority_injection() {
        assert!(Policy::isolated(123, true, None).is_err());
        assert!(Policy::isolated(39100, true, Some(0)).is_err());
        let policy = Policy::isolated(39100, true, Some(46878)).unwrap();
        for raw in [
            "http://receiver.invalid/",
            "https://receiver.invalid:443/event",
            "https://receiver.invalid.example/event",
            "https://me@receiver.invalid/",
            "https://receiver.invalid@other.invalid/",
            "https://receiver.invalid/bad\nheader",
            "https://receiver.invalid\\other.invalid",
            "https://receiver.invalid/#fragment",
        ] {
            assert!(policy.validate_callback(raw).await.is_err(), "{raw}");
            assert!(policy.post_callback(raw).await.is_err(), "{raw}");
        }
        for raw in [
            "https://receiver.invalid/başarı?run=1&key=a%20b",
            "https://receiver.invalid//other.invalid/redirect",
            "https://receiver.invalid?back=https://other.invalid/",
        ] {
            let source = Url::parse(raw).unwrap();
            let request = policy.post_callback(raw).await.unwrap().build().unwrap();
            let url = request.url();
            assert_eq!(url.origin().ascii_serialization(), "http://127.0.0.1:46878");
            assert_eq!(url.path(), source.path());
            assert_eq!(url.query(), source.query());
        }
        let disabled = Policy::isolated(39100, true, None).unwrap();
        assert!(
            disabled
                .post_callback("https://receiver.invalid")
                .await
                .is_err()
        );
    }

    #[tokio::test]
    async fn fixture_files_are_scoped_to_one_worker_and_media_path() {
        let policy = Policy::isolated(39100, true, None).unwrap();
        let image = "http://127.0.0.1:39100/media/image.png";
        assert!(policy.validate_media(image).await.is_ok());
        assert!(
            Policy::isolated(39100, false, None)
                .unwrap()
                .validate_media(image)
                .await
                .is_err()
        );
        assert!(
            policy
                .validate_input("https://media.invalid/data")
                .await
                .is_ok()
        );
        for raw in [
            "http://127.0.0.1:39101/media/x",
            "http://127.0.0.1:39100/media/../infer",
            "http://127.0.0.1:39100/media/%2e%2e/infer",
            "http://127.0.0.1:39100/media/x%2finfer",
            "http://user@127.0.0.1:39100/media/x",
            "https://example.invalid/media/x",
            "https://media.invalid/data",
        ] {
            assert!(policy.validate_media(raw).await.is_err(), "{raw}");
        }
    }

    #[tokio::test]
    async fn service_rejects_unsafe_literals_and_malformed_authorities_before_io() {
        let policy = Policy::service("").unwrap();
        for raw in [
            "file:///etc/hosts",
            "https:///127.0.0.1",
            "http://@127.0.0.1/",
            "http://93.184.216.34:0/",
            "http://93.184.216.34:65536/",
            "http://93.184.216.34\\@other.invalid",
            "http://93.184.216.34 /",
            "http://93.184.216.34/\n",
            "http://0x7f000001/",
            "http://2130706433/",
            "http://127.1/",
            "http://0.0.0.0/",
            "http://10.23.45.67/",
            "http://100.64.0.1/",
            "http://169.254.169.254/",
            "http://172.16.0.1/",
            "http://192.168.1.1/",
            "http://192.0.2.1/",
            "http://198.18.0.1/",
            "http://198.51.100.1/",
            "http://203.0.113.1/",
            "http://224.0.0.1/",
            "http://255.255.255.255/",
            "http://[::1]/",
            "http://[::ffff:169.254.169.254]/",
            "http://[64:ff9b::a9fe:a9fe]/",
            "http://[fc00::1]/",
            "http://[fe80::1]/",
            "http://[ff00::1]/",
            "http://[2001::1]/",
            "http://[2001:db8::1]/",
            "http://[2002:7f00:1::]/",
            "http://[3fff::1]/",
        ] {
            assert!(policy.validate_input(raw).await.is_err(), "{raw}");
            assert!(policy.post_callback(raw).await.is_err(), "{raw}");
        }
        for raw in ["https://93.184.216.34/", "https://[2606:4700:4700::1111]/"] {
            assert!(policy.validate_media(raw).await.is_ok());
            assert!(policy.validate_callback(raw).await.is_ok());
        }
    }

    #[tokio::test]
    async fn service_exceptions_are_exact_and_never_permit_credentials() {
        for name in [
            "*",
            "*.internal",
            "object:443",
            "https://example.org",
            "foo/bar",
        ] {
            assert!(Policy::service(name).is_err(), "{name}");
        }
        let policy = Policy::service("127.0.0.1, ::1").unwrap();
        assert!(policy.validate_input("http://[::1]/").await.is_ok());
        assert!(
            policy
                .validate_callback("https://127.0.0.1:9111/path")
                .await
                .is_ok()
        );
        assert!(policy.validate_input("http://127.0.0.2/").await.is_err());
        assert!(
            policy
                .validate_callback("https://me@127.0.0.1/")
                .await
                .is_err()
        );
    }

    #[tokio::test]
    async fn resolver_only_returns_vetted_addresses_for_the_original_name() {
        let private = "10.0.0.4:443".parse().unwrap();
        let public = "93.184.216.34:443".parse().unwrap();
        assert!(matches!(
            pin("example.invalid", [private].into_iter(), false),
            Err(Blocked::NoPublicAddress)
        ));
        let pinned = pin("example.invalid", [private, public].into_iter(), false).unwrap();
        let resolve = |name: &str| pinned.resolve(name.parse().unwrap());
        assert_eq!(
            resolve("example.invalid")
                .await
                .unwrap()
                .collect::<Vec<_>>(),
            [public]
        );
        assert!(resolve("other.invalid").await.unwrap().next().is_none());
    }

    #[tokio::test]
    async fn http_preserves_the_authority_on_a_pinned_connection() {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let addr = listener.local_addr().unwrap();
        let host = "local-test.invalid";
        let authority = format!("{host}:{}", addr.port());
        let target = Target {
            url: parse(&format!("http://{authority}/image")).unwrap(),
            pin: Some(pin(host, [addr].into_iter(), true).unwrap()),
        };
        let serve = async {
            let (socket, _) = listener.accept().await.unwrap();
            let mut lines = BufReader::new(socket).lines();
            let mut headers = Vec::new();
            while let Some(line) = lines.next_line().await.unwrap() {
                if line.is_empty() {
                    break;
                }
                headers.push(line.to_ascii_lowercase());
            }
            assert!(headers.contains(&format!("host: {authority}")));
            lines
                .into_inner()
                .into_inner()
                .write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
                .await
                .unwrap();
        };
        let send = target.request(reqwest::Method::GET).unwrap().send();
        let (response, ()) = timeout(Duration::from_secs(5), async { tokio::join!(send, serve) })
            .await
            .unwrap();
        assert!(response.unwrap().status().is_success());
    }
}
