//! Exercised through tests/check_leases.py. No application DSNs or real queues.
use babilus_jobs::store::{Outcome, claim, claim_with_cleanup, finish, heartbeat, recover, retry};
use deadpool_postgres::{Manager, Pool};
use serde_json::{Value, json};
use std::{
    path::{Path, PathBuf},
    time::Duration,
};
use tokio::time::{sleep, timeout};
use tokio_postgres::{Config, NoTls};

async fn database() -> Pool {
    let path = PathBuf::from(
        std::env::var_os("BABILUS_LEASE_TEST_ROOT").expect("Run tests/integration/check_leases.py"),
    );
    assert_eq!(path.canonicalize().unwrap(), path);
    assert_eq!(path.parent(), Some(Path::new("/tmp")));
    assert!(
        path.file_name()
            .unwrap()
            .to_str()
            .unwrap()
            .starts_with("babilus-leases-")
    );
    let directory = path.join("rust");
    let mut cfg = Config::new();
    cfg.host_path(&directory).user("pilot").dbname("pilot");
    let pool = Pool::builder(Manager::new(cfg, NoTls))
        .max_size(6)
        .build()
        .unwrap();
    let db = pool.get().await.unwrap();
    let private: bool = db
        .query_one(
            "SELECT current_database()='pilot' AND current_user='pilot'
           AND inet_server_addr() IS NULL AND current_setting('data_directory')=$1",
            &[&directory.join("pg").to_str().unwrap()],
        )
        .await
        .unwrap()
        .get(0);
    assert!(private);
    pool
}

fn completed() -> Outcome {
    Outcome {
        result: Some(json!({
            "message":"örnek","tenant_id":"must-be-replaced",
            "enrichment":{"source":"cloud","usage":{"input_tokens":4,"output_tokens":6}}
        })),
        error: None,
        duration_ms: 27,
        cloud_tokens: 8,
        ttl_seconds: 300,
    }
}

async fn prepare(db: &Pool) {
    db.get().await.unwrap().batch_execute(
        r#"INSERT INTO jobs(id,tenant_id,job_type,payload_json,callback_url,idempotency_key)
           SELECT id,id,'recognize','{"processing":{"language":"tr"},"source":"private-input"}',
               CASE WHEN id!='without-callback' THEN 'https://callback.invalid' END,'idem-'||id
           FROM unnest(ARRAY['success','timeout','without-callback','rollback']) AS tests(id);
           INSERT INTO job_callback_secrets(job_id,key_version,ciphertext)
               SELECT id,'v1','opaque-fixture' FROM jobs WHERE callback_url IS NOT NULL;
           UPDATE jobs SET queued_at='infinity' WHERE id='timeout';
           ALTER TABLE job_deliveries ADD CONSTRAINT inject_outbox_error CHECK(job_id!='rollback');"#
    ).await.unwrap();
}

async fn single_owner(db: &Pool) {
    let cleanup = |priority: String| async move {
        assert_eq!(priority, "normal");
        let other = db.get().await.unwrap();
        let denied = other
            .query(
                "SELECT 1 FROM jobs WHERE id='success' FOR UPDATE NOWAIT",
                &[],
            )
            .await;
        assert!(denied.is_err_and(
            |err| err.code() == Some(&tokio_postgres::error::SqlState::LOCK_NOT_AVAILABLE)
        ));
    };
    let first = claim_with_cleanup(db, "success", 30, cleanup)
        .await
        .unwrap()
        .unwrap();
    assert_eq!(first.attempts, 1);
    assert!(first.queue_wait_ms.is_some_and(|ms| ms >= 0.0));
    assert!(claim(db, "success", 30).await.unwrap().is_none());
    assert!(heartbeat(db, &first, 60).await.unwrap());
    assert!(retry(db, &first, 5).await.unwrap());
    let (left, right) = tokio::join!(claim(db, "success", 30), claim(db, "success", 30));
    let second = left
        .unwrap()
        .xor(right.unwrap())
        .expect("exactly one new lease");
    assert_ne!(second.lease_id, first.lease_id);
    assert_eq!(second.admission_seq, first.admission_seq);
    assert_eq!(second.attempts, 2);
    assert!(!heartbeat(db, &first, 30).await.unwrap());
    assert!(!retry(db, &first, 7).await.unwrap());
    assert!(!finish(db, &first, completed()).await.unwrap());
    assert!(finish(db, &second, completed()).await.unwrap());
    assert!(!finish(db, &second, completed()).await.unwrap());
    let row = db
        .get()
        .await
        .unwrap()
        .query_one(
            "SELECT status,request_count,cloud_tokens,expires_at>now() AS valid,
                d.key_version=s.key_version AND d.ciphertext=s.ciphertext AS frozen
         FROM jobs j JOIN job_usage_events u USING(run_id)
         JOIN job_deliveries d USING(run_id) JOIN job_callback_secrets s ON s.job_id=j.id
         WHERE j.id='success'",
            &[],
        )
        .await
        .unwrap();
    assert_eq!(row.get::<_, &str>("status"), "completed");
    assert_eq!(row.get::<_, i32>("request_count"), 1);
    assert_eq!(row.get::<_, i64>("cloud_tokens"), 15);
    assert!(row.get::<_, bool>("valid") && row.get::<_, bool>("frozen"));
}

async fn lease_expiration(db: &Pool) {
    let first = claim(db, "timeout", 30).await.unwrap().unwrap();
    assert!(first.queue_wait_ms.is_none());
    let mut conn = db.get().await.unwrap();
    conn.execute(
        "UPDATE jobs SET lease_expires_at=clock_timestamp()+interval '1 second'
        WHERE id='timeout'",
        &[],
    )
    .await
    .unwrap();
    let lock = conn.transaction().await.unwrap();
    lock.query_one("SELECT 1 FROM jobs WHERE id='timeout' FOR UPDATE", &[])
        .await
        .unwrap();
    // A lock-only wait must still force a fresh lease clock check after unlock.
    let delayed = heartbeat(db, &first, 30);
    tokio::pin!(delayed);
    assert!(
        timeout(Duration::from_millis(100), &mut delayed)
            .await
            .is_err()
    );
    sleep(Duration::from_secs(1)).await;
    assert_eq!(
        timeout(Duration::from_secs(2), recover(db, 2, 300))
            .await
            .unwrap()
            .unwrap(),
        (vec![], vec![])
    );
    lock.commit().await.unwrap();
    assert!(!delayed.await.unwrap());
    assert!(!retry(db, &first, 8).await.unwrap());
    assert!(!finish(db, &first, completed()).await.unwrap());
    assert_eq!(
        recover(db, 2, 300).await.unwrap(),
        (vec!["timeout".into()], vec![])
    );
    let second = claim(db, "timeout", 30).await.unwrap().unwrap();
    assert!(second.queue_wait_ms.is_some());
    conn.execute(
        "UPDATE jobs SET lease_expires_at=clock_timestamp()-interval '1 second'
        WHERE id='timeout'",
        &[],
    )
    .await
    .unwrap();
    assert_eq!(
        recover(db, 2, 300).await.unwrap(),
        (vec![], vec!["timeout".into()])
    );
    assert!(!finish(db, &second, completed()).await.unwrap());
    let requests: i32 = conn
        .query_one(
            "SELECT request_count FROM job_usage_events WHERE job_id='timeout'",
            &[],
        )
        .await
        .unwrap()
        .get(0);
    assert_eq!(requests, 0);
    assert_eq!(recover(db, 2, 300).await.unwrap(), (vec![], vec![]));
}

async fn retention_and_rollback(db: &Pool) {
    let conn = db.get().await.unwrap();
    conn.batch_execute("UPDATE job_deliveries SET state='exhausted' WHERE job_id='timeout'")
        .await
        .unwrap();
    recover(db, 2, 300).await.unwrap();
    let retained = || async {
        conn.query_one("SELECT count(*) FROM job_deliveries WHERE key_version IS NOT NULL AND ciphertext IS NOT NULL",&[]).await.unwrap().get::<_,i64>(0)
    };
    assert_eq!(retained().await, 2);
    conn.batch_execute(
        "UPDATE job_callback_secrets SET expires_at=now()-interval '1 second'
        WHERE job_id IN ('success','timeout')",
    )
    .await
    .unwrap();
    recover(db, 2, 300).await.unwrap();
    assert_eq!(retained().await, 1);
    assert!(conn.query_one(
        "SELECT EXISTS(SELECT FROM job_deliveries WHERE job_id='success' AND state='pending' AND ciphertext IS NOT NULL)
           AND NOT EXISTS(SELECT FROM job_callback_secrets WHERE job_id IN ('success','timeout'))",&[]
    ).await.unwrap().get::<_,bool>(0));

    let job = claim(db, "rollback", 30).await.unwrap().unwrap();
    assert!(finish(db, &job, completed()).await.is_err());
    assert!(heartbeat(db, &job, 30).await.unwrap());
    assert!(conn.query_one(
        "SELECT NOT EXISTS(SELECT FROM job_usage_events WHERE job_id='rollback')
           AND NOT EXISTS(SELECT FROM usage_daily WHERE tenant_id='rollback')
           AND NOT EXISTS(SELECT FROM job_deliveries WHERE job_id='rollback')
           AND EXISTS(SELECT FROM job_callback_secrets WHERE job_id='rollback' AND expires_at IS NULL)",&[]
    ).await.unwrap().get::<_,bool>(0));

    let job = claim(db, "without-callback", 30).await.unwrap().unwrap();
    let failed = Outcome {
        result: None,
        error: Some("worker failure"),
        cloud_tokens: 6,
        ..completed()
    };
    assert!(finish(db, &job, failed).await.unwrap());
    let stored: Value = conn
        .query_one(
            "SELECT jsonb_build_array(status,error_message,request_count,cloud_tokens)
         FROM jobs JOIN usage_daily USING(tenant_id) WHERE id='without-callback'",
            &[],
        )
        .await
        .unwrap()
        .get(0);
    assert_eq!(stored, json!(["failed", "worker failure", 1, 6]));
}

#[tokio::test]
#[ignore = "requires the disposable database created by tests/integration/check_leases.py"]
async fn private_lease_contract() {
    let db = database().await;
    prepare(&db).await;
    single_owner(&db).await;
    lease_expiration(&db).await;
    retention_and_rollback(&db).await;
}
