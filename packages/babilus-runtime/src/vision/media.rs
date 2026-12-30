//! Bounded media transport. Every redirect receives its own outbound check
//! before opening a connection. Fixture traffic stays entirely on loopback.
use super::Failure;
use crate::Gateway;
use crate::operations::Rejection;
use crate::worker::{bounded, encoded};
use axum::http::header;
use babilus_jobs::outbound::Blocked;
use base64::{Engine as _, engine::general_purpose::STANDARD};
use image::{AnimationDecoder, ImageDecoder, ImageFormat, ImageReader};
use reqwest::Url;
use std::{io::Cursor, sync::LazyLock};
use tokio::sync::{Semaphore, SemaphorePermit};

mod avif;

// Keep both equal to the MAX_IMAGE_BYTES and MAX_IMAGE_PIXELS defaults of the workers.
const MAX_IMAGE_BYTES: usize = 32 * 1024 * 1024;
const MAX_PIXELS: u64 = 50_000_000;
// An image stays in memory until its last model has answered. Hold no more than the
// GPU can work on, with one more in preparation. Startup has checked the setting.
static SLOTS: LazyLock<Semaphore> = LazyLock::new(|| {
    let running = crate::runtime::vision_concurrency().unwrap_or(1);
    Semaphore::new(running + 1)
});

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Error {
    Unavailable,
    Rejected(Rejection),
}

impl From<Rejection> for Error {
    fn from(reason: Rejection) -> Self {
        Self::Rejected(reason)
    }
}

// The synchronous vision API keeps its three provider outcomes.
impl From<Error> for Failure {
    fn from(error: Error) -> Self {
        match error {
            Error::Unavailable => Self::Unavailable,
            Error::Rejected(_) => Self::Failed,
        }
    }
}

pub(crate) struct Image {
    pub data: String,
    pub pdf: bool,
    pub(super) mime_type: &'static str,
    _slot: SemaphorePermit<'static>,
}

pub(super) async fn validate(app: &Gateway, value: &str) -> Result<Url, &'static str> {
    app.outbound
        .validate_media(value)
        .await
        .map_err(|error| match error {
            Blocked::Scheme => "image_url: scheme must be http or https",
            Blocked::Credentials => "image_url: URL credentials are not allowed",
            Blocked::Host => "image_url: URL has no host",
            Blocked::Invalid => "image_url: invalid URL or port",
            Blocked::Authority => "image_url: invalid host or port",
            Blocked::Forbidden => "image_url: address is in a forbidden range",
            Blocked::NoPublicAddress => "image_url: host resolves only to forbidden addresses",
            _ => "image_url: cannot resolve host",
        })
}

async fn download(policy: &babilus_jobs::outbound::Policy, mut url: Url) -> Result<Vec<u8>, Error> {
    for _ in 0..=5 {
        let response = policy
            .get_media(&url)
            .await
            .map_err(|err| match err {
                Blocked::Transport | Blocked::Unresolved => Error::Unavailable,
                _ => Rejection::SourceUrl.into(),
            })?
            .header(header::ACCEPT_ENCODING, "identity")
            .send()
            .await
            .map_err(|_| Error::Unavailable)?;
        let status = response.status();
        if matches!(status.as_u16(), 301 | 302 | 303 | 307 | 308) {
            let location = response
                .headers()
                .get(header::LOCATION)
                .and_then(|s| s.to_str().ok())
                .ok_or(Rejection::SourceUrl)?;
            if location.contains('\\') || location.chars().any(char::is_control) {
                return Err(Rejection::SourceUrl.into());
            }
            let next = url.join(location).map_err(|_| Rejection::SourceUrl)?;
            if url.scheme() == "https" && next.scheme() == "http" {
                return Err(Rejection::SourceUrl.into());
            }
            url = next;
            continue;
        }
        if status.is_server_error() || matches!(status.as_u16(), 408 | 429) {
            return Err(Error::Unavailable);
        }
        if !status.is_success() {
            return Err(match status.as_u16() {
                401 | 403 => Rejection::SourceForbidden,
                404 | 410 => Rejection::SourceNotFound,
                _ => Rejection::SourceHttp,
            }
            .into());
        }
        if encoded(&response) {
            return Err(Rejection::MediaInvalid.into());
        }
        return bounded(response, MAX_IMAGE_BYTES)
            .await
            .map_err(|error| match error {
                Failure::Unavailable => Error::Unavailable,
                _ => Rejection::MediaSize.into(),
            });
    }
    Err(Rejection::SourceUrl.into())
}

fn charge(remaining: &mut u64, dimensions: (u32, u32)) -> Result<(), Rejection> {
    let area = u64::from(dimensions.0) * u64::from(dimensions.1);
    if area == 0 {
        return Err(Rejection::MediaInvalid);
    }
    *remaining = remaining.checked_sub(area).ok_or(Rejection::MediaPixels)?;
    Ok(())
}

fn unreadable(error: image::ImageError) -> Rejection {
    match error {
        image::ImageError::Unsupported(_) => Rejection::MediaType,
        image::ImageError::Limits(_) => Rejection::MediaPixels,
        _ => Rejection::MediaInvalid,
    }
}

fn frames(frames: image::Frames<'_>, dimensions: (u32, u32)) -> Result<(), Rejection> {
    let mut budget = MAX_PIXELS;
    for frame in frames {
        charge(&mut budget, dimensions)?;
        frame.map_err(unreadable)?;
    }
    if budget == MAX_PIXELS {
        return Err(Rejection::MediaInvalid);
    }
    Ok(())
}

fn raster(bytes: &[u8]) -> Result<&'static str, Rejection> {
    // MP4, QuickTime and HEIF share this container with AVIF.
    if bytes.get(4..8) == Some(b"ftyp") {
        avif::validate(bytes)?;
        return Ok("image/avif");
    }
    if bytes.is_empty() {
        return Err(Rejection::MediaInvalid);
    }
    let cursor = || Cursor::new(bytes);
    let format = image::guess_format(bytes).map_err(|_| Rejection::MediaType)?;
    // Inspect declared dimensions before decoding any frame.
    let mut limits = image::Limits::default();
    limits.max_alloc = Some(MAX_PIXELS * 8);
    let mut reader = ImageReader::with_format(cursor(), format);
    reader.limits(limits.clone());
    let dimensions = reader.into_dimensions().map_err(unreadable)?;
    let mut remaining = MAX_PIXELS;
    charge(&mut remaining, dimensions)?;
    match format {
        ImageFormat::Tiff => {
            let invalid = |_| Rejection::MediaInvalid;
            let mut decoder = tiff::decoder::Decoder::new(cursor()).map_err(invalid)?;
            while decoder.more_images() {
                decoder.next_image().map_err(invalid)?;
                charge(&mut remaining, decoder.dimensions().map_err(invalid)?)?;
            }
            return Ok(format.to_mime_type());
        }
        ImageFormat::Gif => {
            let mut decoder = image::codecs::gif::GifDecoder::new(cursor()).map_err(unreadable)?;
            decoder.set_limits(limits).map_err(unreadable)?;
            frames(decoder.into_frames(), dimensions)?;
            return Ok(format.to_mime_type());
        }
        ImageFormat::WebP => {
            let mut decoder =
                image::codecs::webp::WebPDecoder::new(cursor()).map_err(unreadable)?;
            if decoder.has_animation() {
                decoder.set_limits(limits).map_err(unreadable)?;
                frames(decoder.into_frames(), dimensions)?;
                return Ok(format.to_mime_type());
            }
        }
        ImageFormat::Png => {
            let mut decoder = image::codecs::png::PngDecoder::new(cursor()).map_err(unreadable)?;
            if decoder.is_apng().map_err(unreadable)? {
                decoder.set_limits(limits).map_err(unreadable)?;
                frames(
                    decoder.apng().map_err(unreadable)?.into_frames(),
                    dimensions,
                )?;
                return Ok(format.to_mime_type());
            }
        }
        ImageFormat::Bmp | ImageFormat::Jpeg => {}
        _ => return Err(Rejection::MediaType),
    }
    let mut reader = ImageReader::with_format(cursor(), format);
    reader.limits(limits);
    reader.decode().map_err(unreadable)?;
    Ok(format.to_mime_type())
}

pub(crate) async fn prepare(app: &Gateway, url: Url, allow_pdf: bool) -> Result<Image, Error> {
    let slot = SLOTS.acquire().await.map_err(|_| Error::Unavailable)?;
    prepare_with_slot(app, url, allow_pdf, slot).await
}

pub(crate) async fn prepare_job(app: &Gateway, url: Url, allow_pdf: bool) -> Result<Image, Error> {
    // The consumer bounds the number of waiters and renews their job leases.
    // The FIFO wait owns no image bytes and must not spend the download budget.
    let slot = SLOTS.acquire().await.map_err(|_| Error::Unavailable)?;
    tokio::time::timeout(
        std::time::Duration::from_secs(60),
        prepare_with_slot(app, url, allow_pdf, slot),
    )
    .await
    .unwrap_or(Err(Error::Unavailable))
}

async fn prepare_with_slot(
    app: &Gateway,
    url: Url,
    allow_pdf: bool,
    slot: SemaphorePermit<'static>,
) -> Result<Image, Error> {
    let bytes = download(&app.outbound, url).await?;
    // A cancelled request cannot release admission while its decoder still owns the bytes.
    tokio::task::spawn_blocking(move || {
        let pdf = allow_pdf && bytes.starts_with(b"%PDF-");
        // Use the decoded format. Neither the source URL nor its headers establish MIME.
        let mime_type = if pdf {
            "application/pdf"
        } else {
            raster(&bytes)?
        };
        Ok(Image {
            data: STANDARD.encode(bytes),
            pdf,
            mime_type,
            _slot: slot,
        })
    })
    .await
    .map_err(|_| Error::Unavailable)?
}

pub(crate) async fn frame(encoded: &str) -> Result<Image, Failure> {
    if encoded.is_empty() || encoded.len() > 4 * MAX_IMAGE_BYTES.div_ceil(3) {
        return Err(Failure::Invalid);
    }
    let slot = SLOTS.acquire().await.map_err(|_| Failure::Unavailable)?;
    let data = encoded.to_owned();
    tokio::task::spawn_blocking(move || {
        let bytes = STANDARD.decode(&data).map_err(|_| Failure::Invalid)?;
        if bytes.len() > MAX_IMAGE_BYTES {
            return Err(Failure::Invalid);
        }
        let mime_type = raster(&bytes).map_err(|_| Failure::Invalid)?;
        Ok(Image {
            data,
            pdf: false,
            mime_type,
            _slot: slot,
        })
    })
    .await
    .map_err(|_| Failure::Unavailable)?
}

#[cfg(test)]
mod tests {
    use super::*;
    use babilus_jobs::outbound::Policy;
    use std::time::Duration;
    use tokio::{
        io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
        net::TcpListener,
        time::timeout,
    };

    async fn fetch(responses: &[(&str, &str)]) -> Result<Vec<u8>, Error> {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let url = Url::parse(&format!("http://{}/start", listener.local_addr().unwrap())).unwrap();
        let policy = Policy::service("127.0.0.1").unwrap();
        let serve = async {
            for (path, response) in responses {
                let (stream, _) = listener.accept().await.unwrap();
                let mut lines = BufReader::new(stream).lines();
                let request = lines.next_line().await.unwrap().unwrap();
                assert_eq!(request, format!("GET {path} HTTP/1.1"));
                let mut identity = false;
                while let Some(line) = lines.next_line().await.unwrap() {
                    if line.is_empty() {
                        break;
                    }
                    identity |= line.eq_ignore_ascii_case("accept-encoding: identity");
                    assert!(!line.to_ascii_lowercase().starts_with("authorization:"));
                }
                assert!(identity);
                lines
                    .into_inner()
                    .into_inner()
                    .write_all(response.as_bytes())
                    .await
                    .unwrap();
            }
        };
        let (result, ()) = timeout(Duration::from_secs(5), async {
            tokio::join!(download(&policy, url), serve)
        })
        .await
        .unwrap();
        result
    }

    #[tokio::test]
    async fn service_media_rechecks_redirects_before_connecting() {
        let response = fetch(&[
            (
                "/start",
                "HTTP/1.1 302 Found\r\nLocation: /image?x=a%2Fb\r\nContent-Length: 0\r\n\r\n",
            ),
            (
                "/image?x=a%2Fb",
                "HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\nimg",
            ),
        ])
        .await;
        assert_eq!(response.unwrap(), b"img");
        for dest in [
            "http://127.0.0.2:1/",
            "//user@127.0.0.1:1/",
            "file:///image",
        ] {
            let response = format!(
                "HTTP/1.1 307 Temporary Redirect\r\nLocation: {dest}\r\nContent-Length: 0\r\n\r\n"
            );
            assert_eq!(
                fetch(&[("/start", &response)]).await,
                Err(Rejection::SourceUrl.into())
            );
        }
    }

    #[tokio::test]
    async fn source_statuses_have_separate_reasons_and_keep_their_retries() {
        for (status, expected) in [
            (400, Rejection::SourceHttp.into()),
            (401, Rejection::SourceForbidden.into()),
            (403, Rejection::SourceForbidden.into()),
            (404, Rejection::SourceNotFound.into()),
            (410, Rejection::SourceNotFound.into()),
            (408, Error::Unavailable),
            (429, Error::Unavailable),
            (503, Error::Unavailable),
        ] {
            let response = format!("HTTP/1.1 {status} Test\r\nContent-Length: 7\r\n\r\nprivate");
            assert_eq!(fetch(&[("/start", &response)]).await, Err(expected));
        }
    }

    #[test]
    fn unsupported_and_damaged_files_have_separate_reasons() {
        let mut jpeg = Vec::new();
        image::codecs::jpeg::JpegEncoder::new(&mut jpeg)
            .encode(&[128; 64 * 64], 64, 64, image::ExtendedColorType::L8)
            .unwrap();
        assert_eq!(raster(&jpeg), Ok("image/jpeg"));
        for (bytes, reason) in [
            (
                &b"\0\0\0\x18ftypisom\0\0\x02\0isommp42"[..],
                Rejection::MediaType,
            ),
            (b"\0\0\0\x14ftypqt  \0\0\0\0qt  ", Rejection::MediaType),
            (b"\0\0\0\x18ftypheic\0\0\0\0mif1heic", Rejection::MediaType),
            (b"\0\0\0\x18ftypmif1\0\0\0\0mif1heic", Rejection::MediaType),
            (b"\x1a\x45\xdf\xa3webm", Rejection::MediaType),
            (b"%PDF-1.7", Rejection::MediaType),
            (b"<!doctype html>", Rejection::MediaType),
            (b"", Rejection::MediaInvalid),
            (b"\0\0\0\x18ftypav", Rejection::MediaInvalid),
            (
                b"\0\0\0\x18ftypavif\0\0\0\0avifmif1",
                Rejection::MediaInvalid,
            ),
            (&jpeg[..20], Rejection::MediaInvalid),
        ] {
            assert_eq!(raster(bytes), Err(reason), "{bytes:?}");
        }
    }

    #[test]
    fn camera_photos_fit_the_pixel_limit() {
        // 45 MP is a common full-frame camera size.
        let mut photo = Vec::new();
        image::codecs::jpeg::JpegEncoder::new(&mut photo)
            .encode(
                &vec![128; 8256 * 5504],
                8256,
                5504,
                image::ExtendedColorType::L8,
            )
            .unwrap();
        assert_eq!(raster(&photo), Ok("image/jpeg"));
        // Raise the declared height in the frame header above the limit.
        let header = photo.windows(2).position(|s| s == b"\xff\xc0").unwrap();
        assert_eq!(photo[header + 5..header + 7], 5504_u16.to_be_bytes());
        photo[header + 5..header + 7].copy_from_slice(&6057_u16.to_be_bytes());
        assert_eq!(raster(&photo), Err(Rejection::MediaPixels));
        for (dimensions, fits) in [((10_000, 5000), true), ((10_001, 5000), false)] {
            let mut remaining = MAX_PIXELS;
            assert_eq!(charge(&mut remaining, dimensions).is_ok(), fits);
        }
    }

    #[tokio::test]
    async fn service_media_enforces_size_and_encoding_limits() {
        let largest = "x".repeat(MAX_IMAGE_BYTES);
        let response = format!("HTTP/1.1 200 OK\r\nContent-Length: 33554432\r\n\r\n{largest}");
        let body = fetch(&[("/start", &response)]).await.unwrap();
        assert_eq!(body.len(), 32 * 1024 * 1024);
        for (response, reason) in [
            (
                "HTTP/1.1 200 OK\r\nContent-Length: 33554433\r\n\r\n",
                Rejection::MediaSize,
            ),
            (
                "HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: 3\r\n\r\nimg",
                Rejection::MediaInvalid,
            ),
        ] {
            assert_eq!(fetch(&[("/start", response)]).await, Err(reason.into()));
        }
    }
}
