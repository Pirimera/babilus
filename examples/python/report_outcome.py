"""Call from a trusted application with its existing authenticated httpx client."""

from uuid import UUID

import httpx


def report(
    client: httpx.Client,
    run_id: UUID,
    event_id: UUID,
    decision: str,
    correction_ms: int | None = None,
) -> bool:
    """Persist event_id with the human decision before retrying. Return True on first write."""
    response = client.post(
        f"/v1/runs/{run_id}/outcomes",
        json={
            "event_id": str(event_id),
            "decision": decision,
            "correction_ms": correction_ms,
        },
        follow_redirects=False,
    )
    response.raise_for_status()
    return response.json()["duplicate"] is False
