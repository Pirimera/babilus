//! Local speech synthesis. Only verified, non-silent PCM may be returned or charged.
use crate::{Error, Gateway, admission::Stores, operations::provider_span, voices};
use axum::{
    Json, Router,
    extract::{State, rejection::JsonRejection},
    http::{HeaderMap, StatusCode},
    response::{IntoResponse, Response},
    routing::post,
};
use base64::{Engine as _, engine::general_purpose::STANDARD};
use serde::{Deserialize, Serialize, de::IgnoredAny};
use serde_json::{Value, json};
use std::time::Duration;
use tokio::sync::Semaphore;

const MAX_TEXT: usize = 16 * 1024;
const MAX_AUDIO: usize = 16 * 1024 * 1024;
// Bound simultaneous downloads plus base64/PCM decoding, even on cancellation.
static AUDIO_SLOTS: Semaphore = Semaphore::const_new(2);

pub fn routes() -> Router<Gateway> {
    Router::new().route("/v1/audio/tts", post(synthesize))
}

#[derive(Deserialize)]
struct Input {
    tenant_id: String,
    text: String,
    voice_profile_id: Option<String>,
    #[serde(default = "voices::default_locale")]
    locale: String,
    #[serde(default = "wav")]
    format: String,
}

fn wav() -> String {
    "wav".to_owned()
}

fn failed() -> Error {
    Error::new(
        StatusCode::BAD_GATEWAY,
        "TTS_FAILED",
        "TTS worker unavailable",
    )
}

async fn speech_timeout(app: &Gateway, policy: &Value) -> Result<Duration, Error> {
    // Only the local speech worker is supported, even with a tenant routing override.
    let providers = app.config.yaml("providers.yaml").await?;
    let catalog = &providers["providers"];
    let id = crate::routing_catalog::local_provider(catalog, "tts").ok_or_else(failed)?;
    if catalog[id]["worker_service"] != "tts-service"
        || catalog[id]["default_model"]
            .as_str()
            .is_none_or(str::is_empty)
    {
        return Err(failed());
    }
    let routing = app.config.yaml("models/routing.yaml").await?;
    let ms = crate::text::timeout_ms(
        &policy["task_overrides"]["audio_tts"],
        policy,
        &routing["task_routing"]["sync"]["audio_tts"],
    );
    Ok(Duration::from_millis(ms.min(60_000)))
}

async fn infer(app: &Gateway, payload: &Value, budget: Duration) -> Option<Vec<u8>> {
    let _span = provider_span();
    crate::worker::infer(app, "tts-service", payload, budget)
        .await
        .ok()
}

fn little_u16(data: &[u8], offset: usize) -> Option<usize> {
    Some(u16::from_le_bytes(data.get(offset..offset + 2)?.try_into().ok()?) as usize)
}

fn little_u32(data: &[u8], offset: usize) -> Option<usize> {
    Some(u32::from_le_bytes(data.get(offset..offset + 4)?.try_into().ok()?) as usize)
}

// RIFF chunk sizes exclude the padding byte. Skip ancillary chunks without
// allocating; the sample count must fit exactly into the declared data chunk.
fn duration(raw: &[u8]) -> Option<f64> {
    if raw.get(..4)? != b"RIFF"
        || little_u32(raw, 4)?.checked_add(8)? != raw.len()
        || raw.get(8..12)? != b"WAVE"
    {
        return None;
    }
    let mut chunks = &raw[12..];
    let mut format = None;
    while !chunks.is_empty() {
        let tag = chunks.get(..4)?;
        let size = little_u32(chunks, 4)?;
        chunks = chunks.get(8..)?;
        let chunk = chunks.get(..size)?;
        match tag {
            b"fmt " => {
                let channels = little_u16(chunk, 2)?;
                let rate = little_u32(chunk, 4)?;
                let width = little_u16(chunk, 14)?.div_ceil(8);
                if little_u16(chunk, 0)? != 1 || channels == 0 || rate == 0 || width == 0 {
                    return None;
                }
                format = Some((channels * width, rate, if width == 1 { 0x80 } else { 0 }));
            }
            b"data" => {
                let (stride, rate, silence) = format?;
                if !size.is_multiple_of(stride) || chunk.iter().all(|&sample| sample == silence) {
                    return None;
                }
                return Some((size / stride) as f64 / rate as f64);
            }
            _ => {}
        }
        chunks = chunks.get(size.checked_add(size % 2)?..)?;
    }
    None
}

// Decode a unique-key document before projecting the response fields.
#[derive(Deserialize)]
struct Speech {
    status: String,
    task: String,
    #[serde(default)]
    mock: bool,
    error: Option<IgnoredAny>,
    engine: String,
    voice_profile_id: Option<String>,
    content_type: String,
    data_base64: String,
}

#[derive(Serialize)]
struct Audio {
    audio_url: String,
    duration_seconds: f64,
    engine: String,
    mock: bool,
}

fn validate(raw: Vec<u8>, profile: Option<&str>) -> Option<Response> {
    let document = crate::worker_json::decode(&raw)?;
    drop(raw);
    let result: Speech = serde_json::from_value(document).ok()?;
    let encoded = result.data_base64;
    if result.status != "completed"
        || result.task != "tts"
        || result.mock
        || result.error.is_some()
        || result.engine != "espeak-ng"
        || result.voice_profile_id.as_deref() != profile
        || result.content_type != "audio/wav"
        || encoded.len() > 4 * MAX_AUDIO.div_ceil(3)
    {
        return None;
    }
    let wav = STANDARD.decode(&encoded).ok()?;
    if wav.len() > MAX_AUDIO {
        return None;
    }
    let duration_seconds = duration(&wav)?;
    drop(wav);
    let mut audio_url = encoded;
    audio_url.insert_str(0, "data:audio/wav;base64,");
    Some(
        Json(Audio {
            audio_url,
            duration_seconds,
            engine: result.engine,
            mock: false,
        })
        .into_response(),
    )
}

async fn synthesize(
    State(app): State<Gateway>,
    headers: HeaderMap,
    body: Result<Json<Input>, JsonRejection>,
) -> Result<Response, Error> {
    let policy = app.stores.authenticate_app(&headers).await?;
    let Json(body) = body.map_err(|_| Error::invalid())?;
    if body.text.len() > MAX_TEXT
        || body.text.trim().is_empty()
        || body.format != "wav"
        || body.locale.trim().is_empty()
        || body
            .voice_profile_id
            .as_ref()
            .is_some_and(|id| id.trim().is_empty())
    {
        return Err(Error::invalid());
    }
    let tenant = app
        .stores
        .guard(
            &policy,
            Some(&body.tenant_id),
            &["audio_tts", "tts", "audio"],
        )
        .await?;
    app.config.require_local_engine()?;
    let locale = match &body.voice_profile_id {
        Some(id) => {
            Stores::tenant_only(&policy)?;
            voices::speech_locale(&app, &tenant, id).await?
        }
        None => body.locale,
    };
    let payload = json!({"task":"tts", "text":body.text, "locale":locale,
        "voice_profile_id":body.voice_profile_id, "options":{"format":body.format}});
    let budget = speech_timeout(&app, &policy).await?;
    let speech = tokio::time::timeout(budget, async {
        let permit = AUDIO_SLOTS.acquire().await.ok()?;
        let raw = infer(&app, &payload, budget).await?;
        tokio::task::spawn_blocking(move || {
            let _permit = permit;
            validate(raw, body.voice_profile_id.as_deref())
        })
        .await
        .ok()?
    })
    .await
    .ok()
    .flatten()
    .ok_or_else(failed)?;
    app.stores.record_usage(&tenant, 0).await?;
    Ok(speech)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pcm(bits: u16, samples: &[u8]) -> Vec<u8> {
        let mut wav = b"RIFF....WAVEJUNK\x01\0\0\0X\0fmt \x10\0\0\0\x01\0\x01\0".to_vec();
        wav.extend(8000_u32.to_le_bytes());
        wav.extend((8000 * u32::from(bits / 8)).to_le_bytes());
        wav.extend((bits / 8).to_le_bytes());
        wav.extend(bits.to_le_bytes());
        wav.extend(b"data");
        wav.extend((samples.len() as u32).to_le_bytes());
        wav.extend(samples);
        let size = (wav.len() - 8) as u32;
        wav[4..8].copy_from_slice(&size.to_le_bytes());
        wav
    }

    #[test]
    fn pcm_counts_complete_frames_and_honors_unsigned_silence() {
        assert_eq!(duration(&pcm(16, &[1, 0, 2, 0])), Some(2. / 8000.));
        assert_eq!(duration(&pcm(8, &[0x80, 0x80, 0])), Some(3. / 8000.));
        assert_eq!(duration(&pcm(8, &[0x80, 0x80])), None);
        assert_eq!(duration(&pcm(16, &[0; 8])), None);
        assert_eq!(duration(&pcm(16, &[])), None);
        assert_eq!(duration(&pcm(16, &[1; 3])), None);
        assert_eq!(duration(&pcm(0, &[1; 4])), None);
    }

    #[test]
    fn malformed_chunks_cannot_escape_the_riff_boundary() {
        let wav = pcm(16, &[1; 8]);
        for i in 0..wav.len() {
            assert_eq!(duration(&wav[..i]), None);
        }
        for offset in [16, 26, 50] {
            let mut invalid = wav.clone();
            invalid[offset..offset + 4].fill(0xff);
            assert_eq!(duration(&invalid), None);
        }
        for offset in [0, 8, 30, 32, 34, 44, 46] {
            let mut invalid = wav.clone();
            invalid[offset..offset + 4].fill(0);
            assert_eq!(duration(&invalid), None);
        }
    }

    #[test]
    fn requires_matching_profile_even_if_audio_is_valid() {
        let document = json!({
            "status":"completed", "task":"tts", "engine":"espeak-ng",
            "voice_profile_id":"own", "content_type":"audio/wav",
            "data_base64":STANDARD.encode(pcm(16, &[1;64]))
        });
        let bytes = serde_json::to_vec(&document).unwrap();
        assert!(validate(bytes.clone(), Some("own")).is_some());
        assert!(validate(bytes.clone(), Some("other")).is_none());
        assert!(validate(bytes, None).is_none());
    }
}
