//! Storage wire format shared by the gateway and the job consumer.
//! Never substitute a callback credential when validating the original submission.
pub mod outbound;
pub mod outbox;
pub mod store;
use base64::{Engine, engine::general_purpose::STANDARD};
use ring::{
    aead, digest, hkdf, hmac,
    rand::{SecureRandom, SystemRandom},
};
use serde::{
    Deserializer,
    de::{self, MapAccess, Visitor},
};
use serde_json::{Value, json};
use std::{collections::HashMap, fmt};

#[derive(Debug, PartialEq)]
pub struct Unavailable;

struct Keys {
    cipher: aead::LessSafeKey,
    mac: hmac::Key,
}
pub struct Keyring {
    current: String,
    keys: HashMap<String, Keys>,
}

fn derive(raw: &[u8], purpose: &str, version: &str) -> Result<[u8; 32], Unavailable> {
    let prk = hkdf::Salt::new(hkdf::HKDF_SHA256, &[]).extract(raw);
    let info = format!("jobs/v1/{purpose}/{version}");
    let mut out = [0; 32];
    prk.expand(&[info.as_bytes()], hkdf::HKDF_SHA256)
        .map_err(|_| Unavailable)?
        .fill(&mut out)
        .map_err(|_| Unavailable)?;
    Ok(out)
}

// Reject duplicates before serde_json can coalesce entries.
struct KeyVisitor;
impl<'de> Visitor<'de> for KeyVisitor {
    type Value = HashMap<String, Keys>;
    fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("a versioned key map")
    }
    fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Self::Value, A::Error> {
        let mut keys = HashMap::new();
        let invalid = || de::Error::custom("invalid keyring");
        while let Some((version, encoded)) = map.next_entry::<String, String>()? {
            if !(1..=48).contains(&version.len())
                || !version
                    .bytes()
                    .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'_' | b'-'))
                || keys.contains_key(&version)
            {
                return Err(invalid());
            }
            let raw = STANDARD.decode(encoded).map_err(|_| invalid())?;
            if raw.len() != 32 {
                return Err(invalid());
            }
            let cipher = aead::UnboundKey::new(
                &aead::AES_256_GCM,
                &derive(&raw, "callback", &version).map_err(|_| invalid())?,
            )
            .map_err(|_| invalid())?;
            let mac = hmac::Key::new(
                hmac::HMAC_SHA256,
                &derive(&raw, "admission", &version).map_err(|_| invalid())?,
            );
            keys.insert(
                version,
                Keys {
                    cipher: aead::LessSafeKey::new(cipher),
                    mac,
                },
            );
        }
        Ok(keys)
    }
}

pub struct Context<'a>(pub &'a str, pub &'a str, pub &'a str);
impl Context<'_> {
    fn bytes(&self) -> Vec<u8> {
        json!([self.0, self.1, self.2]).to_string().into_bytes()
    }
    fn message(&self, digest: &[u8], secret: &str) -> Vec<u8> {
        [digest, &self.bytes(), secret.as_bytes()].concat()
    }
}

impl Keyring {
    pub fn parse(data: &str, current: String) -> Result<Self, Unavailable> {
        let mut de = serde_json::Deserializer::from_str(data);
        let keys = de.deserialize_map(KeyVisitor).map_err(|_| Unavailable)?;
        de.end().map_err(|_| Unavailable)?;
        if !keys.contains_key(&current) {
            return Err(Unavailable);
        }
        Ok(Self { current, keys })
    }
    pub fn contains(&self, version: &str) -> bool {
        self.keys.contains_key(version)
    }
    pub fn active(&self) -> &str {
        &self.current
    }
    pub fn mac(&self, ctx: &Context<'_>, digest: &[u8], secret: &str) -> Vec<u8> {
        hmac::sign(&self.keys[&self.current].mac, &ctx.message(digest, secret))
            .as_ref()
            .to_vec()
    }
    pub fn verify(
        &self,
        ctx: &Context<'_>,
        digest: &[u8],
        secret: &str,
        version: &str,
        tag: &[u8],
    ) -> Result<bool, Unavailable> {
        let key = self.keys.get(version).ok_or(Unavailable)?;
        Ok(hmac::verify(&key.mac, &ctx.message(digest, secret), tag).is_ok())
    }
    pub fn encrypt(&self, ctx: &Context<'_>, secret: &str) -> Result<Vec<u8>, Unavailable> {
        let mut nonce = [0; 12];
        SystemRandom::new()
            .fill(&mut nonce)
            .map_err(|_| Unavailable)?;
        let mut bytes = secret.as_bytes().to_vec();
        self.keys[&self.current]
            .cipher
            .seal_in_place_append_tag(
                aead::Nonce::assume_unique_for_key(nonce),
                aead::Aad::from(ctx.bytes()),
                &mut bytes,
            )
            .map_err(|_| Unavailable)?;
        let mut output = Vec::from(nonce);
        output.extend(bytes);
        Ok(output)
    }
    pub fn decrypt(
        &self,
        ctx: &Context<'_>,
        version: &str,
        data: &[u8],
    ) -> Result<String, Unavailable> {
        let key = self.keys.get(version).ok_or(Unavailable)?;
        let (nonce, payload) = data.split_at_checked(12).ok_or(Unavailable)?;
        let mut buffer = payload.to_vec();
        let plain = key
            .cipher
            .open_in_place(
                aead::Nonce::try_assume_unique_for_key(nonce).map_err(|_| Unavailable)?,
                aead::Aad::from(ctx.bytes()),
                &mut buffer,
            )
            .map_err(|_| Unavailable)?;
        String::from_utf8(plain.to_vec()).map_err(|_| Unavailable)
    }
}

use babilus_core::compact;
pub fn request_digest(kind: &str, priority: &str, payload: &Value) -> Vec<u8> {
    let mut canonical = String::new();
    compact(&json!([kind, priority, payload]), &mut canonical);
    digest::digest(&digest::SHA256, canonical.as_bytes())
        .as_ref()
        .to_vec()
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn canonical_utf8_and_numbers() {
        let mut out = String::new();
        compact(
            &json!({"ü":"ğ","a":[1e-5,1e-4,1e15,1e16,-0.0,"طلب"]}),
            &mut out,
        );
        assert_eq!(
            out,
            r#"{"a":[1e-05,0.0001,1000000000000000.0,1e+16,-0.0,"طلب"],"ü":"ğ"}"#
        );
    }
    #[test]
    fn rotation_and_tampering() {
        let a = STANDARD.encode([1; 32]);
        let b = STANDARD.encode([2; 32]);
        let keys = json!({"a":a,"b":b}).to_string();
        let old = Keyring::parse(&keys, "a".into()).unwrap();
        let new = Keyring::parse(&keys, "b".into()).unwrap();
        let ctx = Context("job", "tenant", "url");
        let other = Context("job", "other", "url");
        let mut data = old.encrypt(&ctx, "secret").unwrap();
        assert_eq!(new.decrypt(&ctx, "a", &data).unwrap(), "secret");
        assert!(new.decrypt(&other, "a", &data).is_err());
        assert!(new.decrypt(&ctx, "b", &data).is_err());
        data[15] ^= 1;
        assert!(new.decrypt(&ctx, "a", &data).is_err());
        let tag = old.mac(&ctx, b"digest", "secret");
        assert!(new.verify(&ctx, b"digest", "secret", "a", &tag).unwrap());
        assert!(!new.verify(&other, b"digest", "secret", "a", &tag).unwrap());
        assert!(Keyring::parse(&format!(r#"{{"a":"{a}","a":"{b}"}}"#), "a".into()).is_err());
        assert!(Keyring::parse(&keys, "c".into()).is_err());
    }

    #[test]
    fn invalid_keyrings_are_rejected_without_disclosing_material() {
        for encoded in [
            r#""#,
            r#"[]"#,
            r#"{"v1":"?"}"#,
            r#"{"v1":"c2hvcnQ="}"#,
            r#"{"v1":null}"#,
            r#"{"bad key":"..."}"#,
            r#"{"v1":false}"#,
        ] {
            let Err(err) = Keyring::parse(encoded, "v1".into()) else {
                panic!("invalid key accepted")
            };
            assert_eq!(format!("{err:?}"), "Unavailable");
        }
    }

    #[test]
    fn callback_secrets_preserve_unicode_and_are_bound_to_the_original_delivery() {
        let key = STANDARD.encode([7; 32]);
        let keys = Keyring::parse(&json!({"a":key,"b":key}).to_string(), "a".into()).unwrap();
        let destination = "https://receiver.invalid/notify";
        let ctx = Context("job", "tenant", destination);
        let secret = "  gönderim anahtarı 🔐  ";
        let data = keys.encrypt(&ctx, secret).unwrap();
        assert_ne!(data, keys.encrypt(&ctx, secret).unwrap());
        assert_eq!(keys.decrypt(&ctx, "a", &data).unwrap(), secret);
        assert!(keys.decrypt(&ctx, "b", &data).is_err());
        let mac = keys.mac(&ctx, b"request", secret);
        for other in [
            Context("other", "tenant", destination),
            Context("job", "other", destination),
            Context("job", "tenant", "https://receiver.invalid/other"),
        ] {
            assert!(keys.decrypt(&other, "a", &data).is_err());
            assert!(!keys.verify(&other, b"request", secret, "a", &mac).unwrap());
        }
        assert!(
            !keys
                .verify(&ctx, b"request", secret.trim(), "a", &mac)
                .unwrap()
        );
        assert!(!keys.verify(&ctx, b"changed", secret, "a", &mac).unwrap());
    }
}
