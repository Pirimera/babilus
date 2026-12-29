//! A PostgreSQL session lock survives loss of the Redis key. A renewable lease
//! protects a device if the database connection closes while the worker is active.
use super::{Gateway, PROBE, Permit, SHARED, event, key, queue::Ticket};
use deadpool_postgres::Client;
use redis::aio::ConnectionManager;
use std::time::Duration;
use tokio::{
    sync::{oneshot, watch},
    time::{Instant, sleep, timeout, timeout_at},
};
use uuid::Uuid;

const POLL: Duration = Duration::from_millis(250);
const LEASE: Duration = Duration::from_secs(30);

// Session advisory locks belong to the connection, not the transaction.
// A pooled session is reusable only after a confirmed miss or a confirmed unlock.
// If a timeout interrupts the SQL query, discard that connection entirely.
struct Fence {
    device: i32,
    session: Option<Client>,
}

impl Drop for Fence {
    fn drop(&mut self) {
        if let Some(db) = self.session.take() {
            drop(Client::take(db));
        }
    }
}

impl Fence {
    fn db(&self) -> &Client {
        self.session.as_ref().expect("fence owns its session")
    }

    async fn attempt(app: &Gateway, device: i32) -> Result<Option<Self>, ()> {
        let db = app.stores.pg.get().await.map_err(|_| ())?;
        let mut fence = Self {
            device,
            session: Some(db),
        };
        let acquired: bool = fence
            .db()
            .query_one(
                "SELECT pg_try_advisory_lock(hashtext('babilus.gpu'), $1::int)",
                &[&device],
            )
            .await
            .and_then(|row| row.try_get(0))
            .map_err(|_| ())?;
        if acquired {
            return Ok(Some(fence));
        }
        drop(fence.session.take());
        Ok(None)
    }

    async fn release(mut self) {
        let result = timeout(
            PROBE,
            self.db().query_one(
                "SELECT pg_advisory_unlock(hashtext('babilus.gpu'), $1::int)",
                &[&self.device],
            ),
        )
        .await;
        if let Ok(Ok(row)) = result
            && matches!(row.try_get::<_, bool>(0), Ok(true))
        {
            drop(self.session.take());
        } else {
            event("unlock_failed");
        }
    }
}

struct Lease {
    redis: ConnectionManager,
    key: String,
    holder: String,
}

impl Lease {
    async fn install(&mut self) -> Result<bool, ()> {
        let mut cmd = redis::cmd("SET");
        cmd.arg(&self.key)
            .arg(&self.holder)
            .arg("NX")
            .arg("EX")
            .arg(LEASE.as_secs());
        timeout(PROBE, cmd.query_async::<Option<String>>(&mut self.redis))
            .await
            .map_err(|_| ())?
            .map(|s| s.is_some())
            .map_err(|_| ())
    }
    async fn change(&mut self, renew: bool) -> Result<bool, ()> {
        // Never extend or remove a successor's key. Also safe after losing the SET reply.
        const CHANGE: &str = r#"
            if redis.call('GET',KEYS[1])~=ARGV[1] then return 0 end
            if ARGV[2]=='0' then return redis.call('DEL',KEYS[1]) end
            return redis.call('EXPIRE',KEYS[1],ARGV[2])
        "#;
        let mut cmd = redis::cmd("EVAL");
        cmd.arg(CHANGE)
            .arg(1)
            .arg(&self.key)
            .arg(&self.holder)
            .arg(if renew { LEASE.as_secs() } else { 0 });
        timeout(PROBE, cmd.query_async::<bool>(&mut self.redis))
            .await
            .map_err(|_| ())?
            .map_err(|_| ())
    }

    async fn supervise(&mut self, fence: &Fence, mut confirmed: Instant) {
        let mut next = confirmed + LEASE / 3;
        loop {
            let now = Instant::now();
            if fence.db().is_closed() {
                event("fence_lost");
                return;
            }
            let expiry = confirmed + LEASE;
            if now >= expiry {
                event("expired");
                return;
            }
            if now < next {
                sleep(POLL.min(next - now)).await;
                continue;
            }
            match timeout_at(expiry, self.change(true)).await {
                Ok(Ok(true)) => {
                    confirmed = now;
                    next = now + LEASE / 3;
                }
                Ok(Ok(false)) => {
                    event("lost");
                    return;
                }
                Ok(Err(())) => {
                    event("renew_failed");
                    next = Instant::now() + Duration::from_secs(1);
                }
                Err(_) => {
                    event("expired");
                    return;
                }
            }
        }
    }

    async fn own(
        mut self,
        fence: Fence,
        ready: oneshot::Sender<Result<bool, ()>>,
        state: watch::Sender<bool>,
    ) {
        let start = Instant::now();
        let result = match self.install().await {
            Ok(true) if fence.db().is_closed() => Err(()),
            other => other,
        };
        // This task owns both cleanup paths before SET. A dropped caller cannot
        // strand the device until expiry, even if SET has already committed.
        let listening = ready.send(result).is_ok();
        if listening && result == Ok(true) {
            tokio::select! {
                _=state.closed()=>(),
                _=self.supervise(&fence,start)=>{
                    // Cancel pending IO on ownership loss but retain the secondary
                    // fence until the application drops the response or stream.
                    state.send_replace(true);
                    state.closed().await;
                }
            }
        }
        if result != Ok(false) && self.change(false).await.is_err() {
            event("release_failed");
        }
        fence.release().await;
    }
}

pub(super) async fn admit(
    app: &Gateway,
    service: &str,
    group: &str,
    device: i32,
    interactive: bool,
) -> Result<Permit, ()> {
    let shared = service == SHARED;
    let ticket = Ticket::new(app, device, interactive);
    loop {
        // Check even before joining a shared lease. The waiting text request
        // may be in a different process from the owner of a vision batch.
        let rank = ticket.rank().await?;
        if rank != 0 {
            // Fill a new batch promptly without letting late arrivals jump
            // the queue. Only the next batch of waiters needs fast polling.
            sleep(if shared && rank < app.gpu_shared.limit {
                POLL / 10
            } else {
                POLL
            })
            .await;
            continue;
        }
        if shared && let Some(permit) = app.gpu_shared.join(device, Instant::now()) {
            return Ok(permit);
        }
        if let Some(fence) = Fence::attempt(app, device).await? {
            let lease = Lease {
                redis: app.stores.redis.clone(),
                key: key(device),
                holder: format!("{group}:{}", Uuid::new_v4().simple()),
            };
            let (ready, installed) = oneshot::channel();
            let (state, lost) = watch::channel(false);
            app.gpu_leases.spawn(lease.own(fence, ready, state));
            if installed.await.map_err(|_| ())?? {
                return Ok(if shared {
                    app.gpu_shared.publish(device, lost)
                } else {
                    Permit(Some(lost), None, None)
                });
            }
        }
        sleep(POLL).await;
    }
}
