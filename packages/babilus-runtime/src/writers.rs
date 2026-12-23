//! Fair admission to the daily usage UPSERT for simultaneous completions of one tenant.
//! PostgreSQL remains authoritative. Other processes can still write concurrently.
use std::{
    collections::HashMap,
    sync::{Arc, Mutex},
};
use tokio::sync::Mutex as Gate;

const MAX_ACTIVE_TENANTS: usize = 1024;

#[derive(Default)]
pub struct Writers {
    active: Mutex<HashMap<String, Entry>>,
}

struct Entry {
    gate: Arc<Gate<()>>,
    tickets: usize,
}

pub struct Ticket<'a> {
    owner: &'a Writers,
    tenant: &'a str,
    gate: Arc<Gate<()>>,
}

impl Writers {
    pub fn ticket<'a>(&'a self, tenant: &'a str) -> Ticket<'a> {
        let mut active = self.active.lock().expect("writer admission poisoned");
        let gate = if let Some(entry) = active.get_mut(tenant) {
            entry.tickets += 1;
            Arc::clone(&entry.gate)
        } else {
            let next = Arc::new(Gate::new(()));
            // Saturated maps leave the new tenant to PostgreSQL's row lock.
            if active.len() < MAX_ACTIVE_TENANTS {
                active.insert(
                    tenant.to_owned(),
                    Entry {
                        gate: Arc::clone(&next),
                        tickets: 1,
                    },
                );
            }
            next
        };
        Ticket {
            owner: self,
            tenant,
            gate,
        }
    }
}

impl Ticket<'_> {
    pub async fn enter(&self) -> tokio::sync::MutexGuard<'_, ()> {
        self.gate.lock().await
    }
}

impl Drop for Ticket<'_> {
    fn drop(&mut self) {
        let mut active = self.owner.active.lock().expect("writer admission poisoned");
        // A pending acquisition also owns a ticket. Remove the final reference
        // while new arrivals are excluded, including cancellation before entry.
        if let Some(entry) = active.get_mut(self.tenant)
            && Arc::ptr_eq(&entry.gate, &self.gate)
        {
            entry.tickets -= 1;
            if entry.tickets == 0 {
                active.remove(self.tenant);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use tokio::time::{Duration, timeout};
    #[tokio::test]
    async fn cancellation_neither_writes_nor_blocks_another_tenant() {
        let writers = Writers::default();
        let mut writes = 0;
        {
            let first = writers.ticket("one");
            let _guard = first.enter().await;
            let second = async {
                let pending = writers.ticket("one");
                let _guard = pending.enter().await;
                writes += 1;
            };
            assert!(timeout(Duration::from_millis(5), second).await.is_err());
            let other = writers.ticket("other");
            let _other = timeout(Duration::from_millis(50), other.enter())
                .await
                .unwrap();
        }
        assert_eq!(writes, 0);
        assert!(writers.active.lock().unwrap().is_empty());
    }
    #[test]
    fn distinct_tenant_tracking_is_bounded_and_reclaimed() {
        let writers = Writers::default();
        let names: Vec<_> = (0..MAX_ACTIVE_TENANTS + 10)
            .map(|i| i.to_string())
            .collect();
        let tickets: Vec<_> = names.iter().map(|name| writers.ticket(name)).collect();
        assert_eq!(writers.active.lock().unwrap().len(), MAX_ACTIVE_TENANTS);
        drop(tickets);
        assert!(writers.active.lock().unwrap().is_empty());
    }
}
