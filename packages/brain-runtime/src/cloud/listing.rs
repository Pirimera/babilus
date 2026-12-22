//! Read the model list of a configured provider. The request carries no tenant
//! data and reuses the credential bound to that vendor's fixed base URL.
use super::{Endpoint, wire};
use crate::{Gateway, worker};
use reqwest::{StatusCode, header};
use serde_json::Value;
use std::{collections::BTreeMap, time::Duration};

const PAGES: usize = 20;
const MODELS: usize = 5000;
const PAGE_BYTES: usize = 4 * 1024 * 1024;
const BUDGET: Duration = Duration::from_secs(20);

// Stable labels. Provider error text never reaches the database or an admin.
const UNAUTHORIZED: &str = "unauthorized";
const UNAVAILABLE: &str = "unavailable";
const INVALID: &str = "invalid_response";

pub(crate) type Listing = BTreeMap<String, Option<String>>;

fn text(value: &Value) -> Option<&str> {
    value.as_str().filter(|s| {
        !s.trim().is_empty() && s.chars().count() <= 256 && !s.chars().any(char::is_control)
    })
}

/// Add one page and return the cursor of the next page.
fn page(provider: &str, body: &Value, found: &mut Listing) -> Result<Option<String>, &'static str> {
    let google = provider == "google";
    let rows = body[if google { "models" } else { "data" }]
        .as_array()
        .ok_or(INVALID)?;
    for row in rows {
        let (id, name) = if google {
            // Embedding and media models use other operations.
            if !row["supportedGenerationMethods"]
                .as_array()
                .is_some_and(|m| m.iter().any(|v| v == "generateContent"))
            {
                continue;
            }
            let id = text(&row["name"]).ok_or(INVALID)?;
            (
                id.strip_prefix("models/").unwrap_or(id),
                &row["displayName"],
            )
        } else {
            (text(&row["id"]).ok_or(INVALID)?, &row["display_name"])
        };
        if id.is_empty() || id.chars().any(char::is_whitespace) {
            return Err(INVALID);
        }
        found.insert(id.to_owned(), text(name).map(str::to_owned));
    }
    if found.len() > MODELS {
        return Err(INVALID);
    }
    let cursor = if google {
        text(&body["nextPageToken"])
    } else if body["has_more"] == true {
        Some(text(&body["last_id"]).ok_or(INVALID)?)
    } else {
        None
    };
    Ok(cursor.map(str::to_owned))
}

fn request(
    client: &reqwest::Client,
    endpoint: &Endpoint,
    provider: &str,
    cursor: Option<&str>,
) -> reqwest::RequestBuilder {
    let (path, size, next) = match provider {
        "google" => ("/v1beta/models", Some(("pageSize", "1000")), "pageToken"),
        "anthropic" => ("/v1/models", Some(("limit", "1000")), "after_id"),
        _ => ("/models", None, "after"),
    };
    let query: Vec<_> = size.into_iter().chain(cursor.map(|c| (next, c))).collect();
    let mut get = client
        .get(format!("{}{path}", endpoint.base))
        .header(endpoint.header, endpoint.credential.clone())
        .header(header::ACCEPT_ENCODING, "identity");
    if !query.is_empty() {
        get = get.query(&query);
    }
    if provider == "anthropic" {
        get = get.header("anthropic-version", "2023-06-01");
    }
    get
}

async fn collect(app: &Gateway, provider: &str) -> Result<Listing, &'static str> {
    let catalog = app
        .config
        .shared_yaml("providers.yaml")
        .await
        .map_err(|_| UNAVAILABLE)?;
    let endpoint = app
        .cloud
        .endpoints
        .get(provider)
        .filter(|e| e.matches(&catalog["providers"][provider]))
        .ok_or(UNAVAILABLE)?;
    let mut found = Listing::new();
    let mut cursor: Option<String> = None;
    for _ in 0..PAGES {
        // The shared client disables proxies and redirects.
        let response = request(&app.http, endpoint, provider, cursor.as_deref())
            .send()
            .await
            .map_err(|_| UNAVAILABLE)?;
        match response.status() {
            s if s.is_success() => {}
            StatusCode::UNAUTHORIZED | StatusCode::FORBIDDEN => return Err(UNAUTHORIZED),
            _ => return Err(UNAVAILABLE),
        }
        let data = worker::bounded(response, PAGE_BYTES)
            .await
            .map_err(|_| INVALID)?;
        let body = wire::document(&data).ok_or(INVALID)?;
        let next = page(provider, &body, &mut found)?;
        if next.is_none() {
            // An empty list would mark every known model as withdrawn.
            return if found.is_empty() {
                Err(INVALID)
            } else {
                Ok(found)
            };
        }
        if next == cursor {
            return Err(INVALID);
        }
        cursor = next;
    }
    Err(INVALID)
}

pub(crate) async fn list(app: &Gateway, provider: &str) -> Result<Listing, &'static str> {
    tokio::time::timeout(BUDGET, collect(app, provider))
        .await
        .unwrap_or(Err(UNAVAILABLE))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn pages_keep_names_and_follow_the_vendor_cursor() {
        let mut found = Listing::new();
        let next = page(
            "anthropic",
            &json!({"data":[{"id":"a","display_name":"A"}],"has_more":true,"last_id":"a"}),
            &mut found,
        );
        assert_eq!(next, Ok(Some("a".into())));
        assert_eq!(
            page("openai", &json!({"data":[{"id":"b"}]}), &mut found),
            Ok(None)
        );
        let next = page(
            "google",
            &json!({"nextPageToken":"n","models":[
                {"name":"models/g","displayName":"G","supportedGenerationMethods":["generateContent"]},
                {"name":"models/e","supportedGenerationMethods":["embedContent"]}
            ]}),
            &mut found,
        );
        assert_eq!(next, Ok(Some("n".into())));
        let expected: Listing = [("a", Some("A")), ("b", None), ("g", Some("G"))]
            .map(|(id, name)| (id.to_owned(), name.map(str::to_owned)))
            .into();
        assert_eq!(found, expected);
    }

    #[test]
    fn malformed_pages_are_rejected_as_a_whole() {
        for body in [
            json!({}),
            json!({"data":{}}),
            json!({"data":[{"id":1}]}),
            json!({"data":[{"id":""}]}),
            json!({"data":[{"id":"a b"}]}),
            json!({"data":[{"id":"a\u{0}"}]}),
            json!({"data":[{"id":"x".repeat(257)}]}),
            json!({"data":[{"id":"a"}],"has_more":true}),
        ] {
            assert_eq!(page("openai", &body, &mut Listing::new()), Err(INVALID));
        }
    }
}
