//! Console credentials and roles. Storage, sessions and request limits belong to the gateway.
use argon2::{
    Algorithm, Argon2, Params, Version,
    password_hash::{PasswordHasher, PasswordVerifier, phc::PasswordHash},
};
use base64::{Engine, engine::general_purpose::URL_SAFE_NO_PAD};
use hmac::{Hmac, KeyInit, Mac};
use sha1::Sha1;
use sha2::{Digest, Sha256};
use std::{fmt, sync::LazyLock};
use subtle::ConstantTimeEq;

/// Ordered from the fewest to the most permissions.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum Role {
    Viewer,
    Operator,
    Admin,
}

impl Role {
    pub fn parse(name: &str) -> Option<Self> {
        match name {
            "viewer" => Some(Self::Viewer),
            "operator" => Some(Self::Operator),
            "admin" => Some(Self::Admin),
            _ => None,
        }
    }

    pub fn name(self) -> &'static str {
        match self {
            Self::Viewer => "viewer",
            Self::Operator => "operator",
            Self::Admin => "admin",
        }
    }

    pub fn permits(self, required: Self) -> bool {
        self >= required
    }
}

pub fn valid_username(name: &str) -> bool {
    let plain = |b: u8| b.is_ascii_lowercase() || b.is_ascii_digit();
    (3..=64).contains(&name.len())
        && plain(name.as_bytes()[0])
        && name
            .bytes()
            .all(|b| plain(b) || matches!(b, b'.' | b'_' | b'-'))
}

/// The operating system could not provide randomness or memory.
#[derive(Debug)]
pub struct Unavailable;

#[derive(Debug, PartialEq, Eq)]
pub enum PasswordIssue {
    Length,
    Guessable,
}

const COMMON: [&str; 12] = [
    "123456789012",
    "1234567890123",
    "administrator",
    "adminadminadmin",
    "changemechangeme",
    "iloveyouiloveyou",
    "letmeinletmein",
    "passwordpassword",
    "password12345",
    "password123456",
    "qwertyqwerty",
    "qwertyuiop123",
];

/// Length matters more than character classes, which push people to predictable patterns.
pub fn check_new_password(username: &str, password: &str) -> Result<(), PasswordIssue> {
    if !(12..=256).contains(&password.chars().count()) {
        return Err(PasswordIssue::Length);
    }
    let lower = password.to_lowercase();
    let mut distinct: Vec<_> = lower.chars().collect();
    distinct.sort_unstable();
    distinct.dedup();
    if distinct.len() < 5 || lower.contains(username) || COMMON.contains(&lower.as_str()) {
        return Err(PasswordIssue::Guessable);
    }
    Ok(())
}

/// About 19 MiB per call. Callers must bound parallel calls and keep them off the async runtime.
fn argon() -> Argon2<'static> {
    let params = Params::new(19 * 1024, 2, 1, None).expect("fixed Argon2 parameters");
    Argon2::new(Algorithm::Argon2id, Version::V0x13, params)
}

pub fn hash_password(password: &str) -> Result<String, Unavailable> {
    argon()
        .hash_password(password.as_bytes())
        .map(|hash| hash.to_string())
        .map_err(|_| Unavailable)
}

/// Pass `None` for an unknown or inactive user. The call does the same work and returns false.
pub fn verify_password(stored: Option<&str>, password: &str) -> bool {
    static DECOY: LazyLock<Option<String>> = LazyLock::new(|| hash_password("decoy").ok());
    let Some(encoded) = stored.or(DECOY.as_deref()) else {
        return false;
    };
    let matches = PasswordHash::new(encoded)
        .is_ok_and(|hash| argon().verify_password(password.as_bytes(), &hash).is_ok());
    matches && stored.is_some()
}

/// A random session, CSRF or setup token. Store the digest and never the token.
pub struct Token(String);

impl Token {
    pub fn generate() -> Result<Self, Unavailable> {
        let mut bytes = [0; 32];
        getrandom::fill(&mut bytes).map_err(|_| Unavailable)?;
        Ok(Self(URL_SAFE_NO_PAD.encode(bytes)))
    }

    pub fn expose(&self) -> &str {
        &self.0
    }

    pub fn digest(&self) -> [u8; 32] {
        token_digest(&self.0)
    }
}

impl fmt::Debug for Token {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("Token(redacted)")
    }
}

pub fn token_digest(token: &str) -> [u8; 32] {
    Sha256::digest(token.as_bytes()).into()
}

const STEP_SECONDS: u64 = 30;

/// RFC 6238 with SHA-1, six digits and 30 seconds, which every authenticator app supports.
pub struct Totp([u8; 20]);

impl Totp {
    pub fn generate() -> Result<Self, Unavailable> {
        let mut secret = [0; 20];
        getrandom::fill(&mut secret).map_err(|_| Unavailable)?;
        Ok(Self(secret))
    }

    pub fn from_secret(secret: &[u8]) -> Option<Self> {
        secret.try_into().ok().map(Self)
    }

    pub fn secret(&self) -> &[u8; 20] {
        &self.0
    }

    pub fn base32(&self) -> String {
        const ALPHABET: &[u8; 32] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
        // 20 bytes fill exactly 32 characters, so the result needs no padding.
        self.0
            .chunks(5)
            .flat_map(|chunk| {
                let bits = chunk.iter().fold(0_u64, |n, b| n << 8 | u64::from(*b));
                (0..8).map(move |i| ALPHABET[(bits >> (35 - i * 5) & 31) as usize] as char)
            })
            .collect()
    }

    /// The username must satisfy `valid_username`, so it needs no escaping.
    pub fn uri(&self, username: &str) -> String {
        format!(
            "otpauth://totp/Babilus:{username}?secret={}&issuer=Babilus&algorithm=SHA1&digits=6&period=30",
            self.base32()
        )
    }

    fn code(&self, step: u64) -> String {
        let mut mac = Hmac::<Sha1>::new_from_slice(&self.0).expect("HMAC accepts any key length");
        mac.update(&step.to_be_bytes());
        let hash = mac.finalize().into_bytes();
        let offset = usize::from(hash[19] & 15);
        let word = u32::from_be_bytes(hash[offset..offset + 4].try_into().expect("four bytes"));
        format!("{:06}", (word & 0x7fff_ffff) % 1_000_000)
    }

    /// Return the accepted time step. Save it with the user in the same transaction and pass it
    /// as `last_step` next time, so nobody can use a code twice. One step of clock drift is allowed.
    pub fn verify(&self, code: &str, unix_seconds: u64, last_step: Option<u64>) -> Option<u64> {
        let now = unix_seconds / STEP_SECONDS;
        (now.saturating_sub(1)..=now + 1)
            .filter(|step| last_step.is_none_or(|last| *step > last))
            .fold(None, |found, step| {
                let equal: bool = self.code(step).as_bytes().ct_eq(code.as_bytes()).into();
                if equal { Some(step) } else { found }
            })
    }
}

impl fmt::Debug for Totp {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("Totp(redacted)")
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn roles_include_lower_roles_only() {
        let roles = [Role::Viewer, Role::Operator, Role::Admin];
        for (i, held) in roles.into_iter().enumerate() {
            assert_eq!(Role::parse(held.name()), Some(held));
            for (j, required) in roles.into_iter().enumerate() {
                assert_eq!(held.permits(required), i >= j);
            }
        }
        for name in ["", "Admin", "root", "admin "] {
            assert_eq!(Role::parse(name), None);
        }
    }

    #[test]
    fn usernames_match_the_contract_pattern() {
        for name in ["abc", "a.b_c-1", "0ps"] {
            assert!(valid_username(name));
        }
        let long = "a".repeat(65);
        for name in ["", "ab", "Ada", ".abc", "a b", "çağ", "a/b", "a\nb", &long] {
            assert!(!valid_username(name), "{name:?}");
        }
    }

    #[test]
    fn new_passwords_need_length_and_variety() {
        assert_eq!(check_new_password("ada", "kırmızı balık göl"), Ok(()));
        for password in ["kısa parola", &"uzun".repeat(65)] {
            assert_eq!(
                check_new_password("ada", password),
                Err(PasswordIssue::Length)
            );
        }
        for password in ["Password12345", "abababababababab", "my-Ada-is-in-here"] {
            assert_eq!(
                check_new_password("ada", password),
                Err(PasswordIssue::Guessable)
            );
        }
    }

    #[test]
    fn passwords_verify_only_against_their_own_hash() {
        let hash = hash_password("kırmızı balık göl").unwrap();
        assert!(hash.starts_with("$argon2id$v=19$m=19456,t=2,p=1$"));
        assert_ne!(hash, hash_password("kırmızı balık göl").unwrap());
        assert!(verify_password(Some(&hash), "kırmızı balık göl"));
        assert!(!verify_password(Some(&hash), "kirmizi balik gol"));
        assert!(!verify_password(Some("damaged"), "kırmızı balık göl"));
        // Even the decoy's own password must not admit an unknown user.
        assert!(!verify_password(None, "decoy"));
    }

    #[test]
    fn tokens_are_distinct_and_stay_out_of_debug_output() {
        let (a, b) = (Token::generate().unwrap(), Token::generate().unwrap());
        assert_eq!(a.expose().len(), 43);
        assert_ne!(a.expose(), b.expose());
        assert_eq!(a.digest(), token_digest(a.expose()));
        assert!(!format!("{a:?}").contains(a.expose()));
        let totp = Totp::generate().unwrap();
        assert!(!format!("{totp:?}").contains(&totp.base32()));
    }

    const RFC: &[u8] = b"12345678901234567890";

    #[test]
    fn totp_matches_rfc_6238() {
        let totp = Totp::from_secret(RFC).unwrap();
        assert_eq!(totp.base32(), "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ");
        for (time, code) in [
            (59, "287082"),
            (1_111_111_109, "081804"),
            (1_111_111_111, "050471"),
            (1_234_567_890, "005924"),
            (2_000_000_000, "279037"),
            (20_000_000_000, "353130"),
        ] {
            assert_eq!(totp.verify(code, time, None), Some(time / 30));
        }
        assert!(Totp::from_secret(b"short").is_none());
    }

    #[test]
    fn totp_allows_one_step_of_drift_and_no_reuse() {
        let totp = Totp::from_secret(RFC).unwrap();
        let (time, code, step) = (1_234_567_890, "005924", 1_234_567_890 / 30);
        assert_eq!(totp.verify(code, time + 30, None), Some(step));
        assert_eq!(totp.verify(code, time - 30, None), Some(step));
        assert_eq!(totp.verify(code, time + 60, None), None);
        assert_eq!(totp.verify(code, time, Some(step - 1)), Some(step));
        assert_eq!(totp.verify(code, time, Some(step)), None);
        for wrong in ["", "5924", "005925", "0059240", "００５９２４"] {
            assert_eq!(totp.verify(wrong, time, None), None);
        }
    }
}
