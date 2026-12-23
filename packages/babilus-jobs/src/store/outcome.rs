//! A terminal transition, usage event and optional frozen callback share a transaction.
use super::StoreError;
use babilus_core::compact;
use deadpool_postgres::Transaction;
use serde_json::{Value, json};
use tokio_postgres::Row;
use uuid::Uuid;

fn count(value: &Value) -> Result<i64, StoreError> {
    match value {
        Value::Number(n) if n.is_i64() => Ok(n.as_i64().unwrap_or_default().max(0)),
        Value::Number(n) if n.is_u64() => Err(StoreError), // cannot fit a PostgreSQL bigint
        Value::Number(n) => {
            let n = n.as_f64().ok_or(StoreError)?;
            if n >= i64::MAX as f64 {
                return Err(StoreError);
            }
            Ok(n.max(0.0) as i64)
        }
        Value::Bool(v) => Ok(i64::from(*v)),
        _ => Ok(0),
    }
}

fn cloud_tokens(result: &Value) -> Result<i64, StoreError> {
    let enrichment = &result["enrichment"];
    let usage = &enrichment["usage"];
    if enrichment["source"] != "cloud" || usage["meter"] == "cache" {
        return Ok(0);
    }
    let total = count(&usage["total_tokens"])?;
    if total > 0 {
        return Ok(total);
    }
    count(&usage["input_tokens"])?
        .checked_add(count(&usage["output_tokens"])?)
        .ok_or(StoreError)
}

async fn record_usage(tx: &Transaction<'_>, row: &Row, tokens: i64) -> Result<(), StoreError> {
    let run: &str = row.try_get("run_id")?;
    let id: &str = row.try_get("id")?;
    let tenant: &str = row.try_get("tenant_id")?;
    let requests = i32::from(row.try_get::<_, &str>("status")? == "completed" || tokens > 0);
    // The event primary key fences duplicate charging. Failed, unmetered
    // runs still have an event for delivery ordering, but no daily increment.
    tx.execute(
        "WITH event AS (
            INSERT INTO job_usage_events
              (run_id,job_id,tenant_id,date,request_count,cloud_tokens,gpu_seconds)
            VALUES ($1::text::uuid,$2,$3,current_date,$4,$5,0)
            RETURNING *
        )
        INSERT INTO usage_daily (tenant_id,date,request_count,cloud_tokens,gpu_seconds)
        SELECT tenant_id,date,request_count,cloud_tokens,gpu_seconds FROM event
        WHERE request_count>0
        ON CONFLICT (tenant_id,date) DO UPDATE SET
            request_count=usage_daily.request_count+EXCLUDED.request_count,
            cloud_tokens=usage_daily.cloud_tokens+EXCLUDED.cloud_tokens,
            gpu_seconds=usage_daily.gpu_seconds+EXCLUDED.gpu_seconds",
        &[&run, &id, &tenant, &requests, &tokens],
    )
    .await?;
    Ok(())
}

fn callback(
    row: &Row,
    mut result: Value,
    delivery: &str,
    duration_ms: i64,
) -> Result<Vec<u8>, StoreError> {
    if !result.is_object() {
        return Err(StoreError);
    }
    result["delivery_id"] = json!(delivery);
    result["run_id"] = json!(row.try_get::<_, &str>("run_id")?);
    result["job_id"] = json!(row.try_get::<_, &str>("id")?);
    result["tenant_id"] = json!(row.try_get::<_, &str>("tenant_id")?);
    result["job_type"] = json!(row.try_get::<_, &str>("job_type")?);
    result["status"] = json!(row.try_get::<_, &str>("status")?);
    result["error"] = json!(row.try_get::<_, Option<&str>>("error_message")?);
    result["metrics"] = json!({"duration_ms":duration_ms});
    if let Some(processing) = row.try_get::<_, Option<Value>>("processing")?
        && processing
            .as_object()
            .is_some_and(|fields| !fields.is_empty())
    {
        result["processing"] = processing;
    }
    if let Some(key) = row
        .try_get::<_, Option<&str>>("idempotency_key")?
        .filter(|key| !key.is_empty())
    {
        result["idempotency_key"] = json!(key);
    }
    let mut body = String::new();
    compact(&result, &mut body);
    Ok(body.into_bytes())
}

pub(super) async fn record(
    tx: &Transaction<'_>,
    row: &Row,
    duration_ms: i64,
    measured: i64,
    ttl_seconds: i32,
) -> Result<(), StoreError> {
    let result = row
        .try_get::<_, Option<Value>>("result_json")?
        .unwrap_or_else(|| json!({}));
    let tokens = row
        .try_get::<_, i64>("retry_cloud_tokens")?
        .checked_add(measured.max(cloud_tokens(&result)?))
        .ok_or(StoreError)?;
    record_usage(tx, row, tokens).await?;
    if !row.try_get::<_, bool>("has_callback")? {
        return Ok(());
    }
    let delivery = Uuid::new_v4().to_string();
    let body = callback(row, result, &delivery, duration_ms)?;
    let id: &str = row.try_get("id")?;
    // Keep ciphertext entirely inside PostgreSQL. A later administrative
    // retry may change the signing key and must not change this delivery.
    let inserted=tx.execute(
        "INSERT INTO job_deliveries(delivery_id,run_id,job_id,callback_url,body,key_version,ciphertext)
         SELECT $1::text::uuid,j.run_id,j.id,j.callback_url,$2,s.key_version,s.ciphertext
         FROM jobs j LEFT JOIN job_callback_secrets s ON s.job_id=j.id
           AND (s.expires_at IS NULL OR s.expires_at>clock_timestamp())
         WHERE j.id=$3",
        &[&delivery,&body,&id],
    ).await?;
    if inserted != 1 {
        return Err(StoreError);
    }
    tx.execute(
        "UPDATE job_callback_secrets SET expires_at=clock_timestamp()+make_interval(secs=>$2::int)
         WHERE job_id=$1",
        &[&id, &ttl_seconds],
    )
    .await?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cloud_meter_uses_total_or_components_and_ignores_cache_hits() {
        let mut doc = json!({"enrichment":{"source":"cloud","usage":{
            "total_tokens":16,"input_tokens":4.5,"output_tokens":3
        }}});
        assert_eq!(cloud_tokens(&doc), Ok(16));
        doc["enrichment"]["usage"]["total_tokens"] = json!(0);
        assert_eq!(cloud_tokens(&doc), Ok(7));
        doc["enrichment"]["usage"]["meter"] = json!("cache");
        assert_eq!(cloud_tokens(&doc), Ok(0));
        doc["enrichment"]["usage"]["meter"] = json!("provider");
        doc["enrichment"]["source"] = json!("local");
        assert_eq!(cloud_tokens(&doc), Ok(0));
        assert_eq!(cloud_tokens(&Value::Null), Ok(0));
    }

    #[test]
    fn refuses_unrepresentable_consumption_without_wrapping() {
        assert_eq!(count(&json!(u64::MAX)), Err(StoreError));
        let result = json!({"enrichment":{"source":"cloud","usage":{
            "input_tokens":i64::MAX,"output_tokens":1
        }}});
        assert_eq!(cloud_tokens(&result), Err(StoreError));
    }
}
