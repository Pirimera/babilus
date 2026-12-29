//! Choose who may try the device next. Only the fence and lease grant ownership.
use super::{Gateway, PROBE, event};
use tokio::time::timeout;
use uuid::Uuid;

// Use one clock across processes. Preserve arrival order on every poll. After
// 15 seconds a waiting job precedes even newly arrived interactive text.
// Heartbeats expire independently of queue position after eight missed polls.
const TURN: &str = r#"
    local clock = redis.call('TIME')
    local now = clock[1] * 1000000 + clock[2]
    local expired = redis.call('ZRANGEBYSCORE', KEYS[2], '-inf', now - 2000000)
    for _, id in ipairs(expired) do
        redis.call('ZREM', KEYS[1], id)
        redis.call('ZREM', KEYS[2], id)
    end
    redis.call('ZADD', KEYS[1], 'NX', now - tonumber(ARGV[2]), ARGV[1])
    redis.call('ZADD', KEYS[2], now, ARGV[1])
    redis.call('EXPIRE', KEYS[1], 2)
    redis.call('EXPIRE', KEYS[2], 2)
    return redis.call('ZRANK', KEYS[1], ARGV[1])
"#;

pub(super) struct Ticket<'a> {
    app: &'a Gateway,
    order: String,
    live: String,
    id: String,
    interactive: bool,
}

impl<'a> Ticket<'a> {
    pub(super) fn new(app: &'a Gateway, device: i32, interactive: bool) -> Self {
        Self {
            app,
            order: format!("gpu_wait:{device}:order"),
            live: format!("gpu_wait:{device}:live"),
            id: Uuid::new_v4().simple().to_string(),
            interactive,
        }
    }

    pub(super) async fn rank(&self) -> Result<usize, ()> {
        redis::cmd("EVAL")
            .arg(TURN)
            .arg(2)
            .arg(&self.order)
            .arg(&self.live)
            .arg(&self.id)
            .arg(if self.interactive { 15_000_000 } else { 0 })
            .query_async(&mut self.app.stores.redis.clone())
            .await
            .map_err(|_| ())
    }
}

impl Drop for Ticket<'_> {
    fn drop(&mut self) {
        // Also runs on timeout and disconnect. A delayed cleanup can never
        // remove another request, even from the same process or tenant.
        let mut remove = redis::pipe();
        for key in [&self.order, &self.live] {
            remove.cmd("ZREM").arg(key).arg(&self.id).ignore();
        }
        let mut redis = self.app.stores.redis.clone();
        self.app.gpu_leases.spawn(async move {
            if !matches!(
                timeout(PROBE, remove.query_async::<()>(&mut redis)).await,
                Ok(Ok(()))
            ) {
                event("wait_cleanup_failed");
            }
        });
    }
}
