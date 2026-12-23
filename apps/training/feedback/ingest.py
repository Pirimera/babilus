"""Export feedback rows to JSONL datasets for fine-tuning."""

from __future__ import annotations

import asyncio
import json
from datetime import date
from pathlib import Path

from training.dataset.manager import dataset_path

DEFAULT_DATABASE_URL = "postgresql://babilus:babilus@127.0.0.1:5432/babilus"


async def export_feedback_jsonl(
    *,
    database_url: str,
    tenant_id: str,
    task: str,
    output_root: Path | None = None,
) -> Path:
    import asyncpg

    if not tenant_id.strip() or not task.strip():
        raise ValueError("A tenant and task are required for feedback export")
    today = date.today().isoformat()
    out_dir = dataset_path(task, today, tenant_id=tenant_id, root=output_root)
    out_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    out_file = out_dir / "feedback.jsonl"

    conn = await asyncpg.connect(database_url)
    try:
        rows = await conn.fetch(
            """SELECT f.tenant_id, f.task, f.locale, f.input_text, f.model_output,
                      f.human_correction, f.rating
               FROM feedback f JOIN tenant_policies p USING (tenant_id)
               WHERE f.tenant_id=$1 AND f.task=$2 AND f.training_until>now()
                 AND f.created_at>now()-interval '30 days'
                 AND COALESCE(p.policy_json->'enabled','true')='true'::jsonb
                 AND COALESCE(p.policy_json#>'{features,training_feedback}','true')='true'::jsonb
                 AND COALESCE(p.policy_json->'features'->$2::text,'true')='true'::jsonb
                 AND p.policy_json#>'{features,training.export}'='true'::jsonb
                 AND p.policy_json->'features'->('training.export.' || $2)='true'::jsonb
               ORDER BY f.created_at DESC,f.id""",
            tenant_id,
            task,
        )
    finally:
        await conn.close()

    with out_file.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(
                json.dumps(
                    {
                        "tenant_id": row["tenant_id"],
                        "task": row["task"],
                        "locale": row["locale"],
                        "input": row["input_text"],
                        "model_output": row["model_output"],
                        "human_correction": row["human_correction"],
                        "rating": row["rating"],
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )

    return out_file


def main() -> None:
    import os

    database_url = os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)
    database_url = database_url.replace("@postgres:", "@127.0.0.1:")
    task = os.environ.get("TRAINING_TASK", "text_rewrite")
    output = asyncio.run(
        export_feedback_jsonl(
            database_url=database_url,
            tenant_id=os.environ["TRAINING_TENANT_ID"],
            task=task,
        )
    )
    print(f"Exported feedback dataset: {output}")


if __name__ == "__main__":
    main()
