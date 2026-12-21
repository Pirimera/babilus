//! Tenant training feedback. No inference, usage charge or training side effect.
use crate::{Error, Gateway, require_tenant_match};
use axum::{
    Json, Router,
    extract::{
        Query, State,
        rejection::{JsonRejection, QueryRejection},
    },
    http::{HeaderMap, StatusCode},
    routing::get,
};
use serde::Deserialize;
use serde_json::{Value, json};
use uuid::Uuid;

pub fn routes() -> Router<Gateway> {
    Router::new().route("/v1/training/feedback", get(list).post(submit))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Feedback {
    tenant_id: String,
    task: String,
    locale: Option<String>,
    input: Option<String>,
    model_output: Option<String>,
    human_correction: Option<String>,
    rating: Option<i32>,
}

impl Feedback {
    fn valid(&self) -> bool {
        !self.task.trim().is_empty()
            && self.locale.as_ref().is_none_or(|s| !s.trim().is_empty())
            && self.rating.is_none_or(|r| (1..=5).contains(&r))
    }
}

#[derive(Deserialize)]
struct Filter {
    tenant_id: String,
    task: Option<String>,
    limit: Option<i64>,
}

fn require_feedback(policy: &Value, tenant: &str) -> Result<(), Error> {
    require_tenant_match(policy, tenant)?;
    if policy["features"]
        .get("training_feedback")
        .is_some_and(|v| v != true)
    {
        return Err(Error::new(
            StatusCode::FORBIDDEN,
            "FEATURE_DISABLED",
            "Training feedback disabled",
        ));
    }
    Ok(())
}

fn unavailable() -> Error {
    Error::new(
        StatusCode::SERVICE_UNAVAILABLE,
        "STORE_UNAVAILABLE",
        "Feedback store down",
    )
}

async fn submit(
    State(app): State<Gateway>,
    headers: HeaderMap,
    body: Result<Json<Feedback>, JsonRejection>,
) -> Result<(StatusCode, Json<Value>), Error> {
    let policy = app.stores.authenticate(&headers).await?;
    let Json(feedback) = body.map_err(|_| Error::invalid())?;
    if !feedback.valid() {
        return Err(Error::invalid());
    }
    require_feedback(&policy, &feedback.tenant_id)?;
    let id = format!("fb_{}", &Uuid::new_v4().simple().to_string()[..12]);
    let audit_id = format!("aud_{}", &Uuid::new_v4().simple().to_string()[..12]);
    let db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    // Only the task and receipt ID enter the audit log. Keep both writes atomic.
    db.query_one(
        "WITH saved AS (
            INSERT INTO feedback (id, tenant_id, task, locale, input_text, model_output,
                                  human_correction, rating)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            RETURNING id, tenant_id, task
         )
         INSERT INTO audit_log (id, tenant_id, action, actor, details_json)
         SELECT $9, tenant_id, 'feedback.submit', 'tenant:' || tenant_id,
                jsonb_build_object('task', task, 'feedback_id', id)
         FROM saved RETURNING id",
        &[
            &id,
            &feedback.tenant_id,
            &feedback.task,
            &feedback.locale,
            &feedback.input,
            &feedback.model_output,
            &feedback.human_correction,
            &feedback.rating,
            &audit_id,
        ],
    )
    .await
    .map_err(|_| unavailable())?;
    Ok((StatusCode::CREATED, Json(json!({"id":id}))))
}

async fn list(
    State(app): State<Gateway>,
    headers: HeaderMap,
    query: Result<Query<Filter>, QueryRejection>,
) -> Result<Json<Value>, Error> {
    let policy = app.stores.authenticate(&headers).await?;
    let Query(filter) = query.map_err(|_| Error::invalid())?;
    let limit = filter.limit.unwrap_or(50);
    if !(1..=200).contains(&limit) || filter.task.as_ref().is_some_and(|s| s.trim().is_empty()) {
        return Err(Error::invalid());
    }
    require_feedback(&policy, &filter.tenant_id)?;
    let db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    let rows = db
        .query(
            "SELECT jsonb_build_object(
                'tenant_id', tenant_id, 'task', task, 'locale', locale, 'input', input_text,
                'model_output', model_output, 'human_correction', human_correction, 'rating', rating)
             FROM feedback
             WHERE tenant_id=$1 AND ($2::text IS NULL OR task=$2)
             ORDER BY created_at DESC LIMIT $3",
            &[&filter.tenant_id, &filter.task, &limit],
        )
        .await
        .map_err(|_| unavailable())?;
    let items = rows
        .iter()
        .map(|r| r.try_get::<_, Value>(0))
        .collect::<Result<Vec<_>, _>>()
        .map_err(|_| unavailable())?;
    Ok(Json(json!({"items": items})))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn strict_rating_and_nonblank_fields() {
        for bad in [
            json!({"task": " \t "}),
            json!({"locale":" "}),
            json!({"metadata": {}}),
            json!({"rating": true}),
            json!({"rating": "3"}),
            json!({"rating": 3.0}),
            json!({"rating": 0}),
            json!({"rating": 6}),
        ] {
            let mut body = json!({"tenant_id": "demo", "task": "text_rewrite"});
            body.as_object_mut()
                .unwrap()
                .extend(bad.as_object().unwrap().clone());
            assert!(!serde_json::from_value::<Feedback>(body).is_ok_and(|v| v.valid()));
        }
    }

    #[test]
    fn feature_flag_requires_a_boolean() {
        let mut policy = json!({"tenant_id":"demo", "features":{}});
        assert!(require_feedback(&policy, "demo").is_ok());
        assert!(require_feedback(&policy, "other").is_err());
        for flag in [json!("true"), json!(false), json!(null), json!(1)] {
            policy["features"]["training_feedback"] = flag;
            assert!(require_feedback(&policy, "demo").is_err());
        }
    }
}
