"""Training consent and scope in a disposable PostgreSQL database."""

import asyncio
import json
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

import asyncpg

from tools.lib.isolated import ROOT, stores

sys.path.insert(0, str(ROOT / "apps"))
from training.feedback.ingest import export_feedback_jsonl


async def main():
    with TemporaryDirectory() as folder, ExitStack() as stack:
        root = Path(folder)
        stores(root, "scope", stack)
        url = f"postgresql://pilot@/postgres?host={root}/scope"
        db = await asyncpg.connect(url)
        try:
            await db.execute((ROOT / "database/schema/init.sql").read_text())
            await db.execute("""
            INSERT INTO tenant_policies(tenant_id,policy_json)
            SELECT t,jsonb_build_object('tenant_id',t,'features',
              '{"training.export":true,"training.export.rewrite":true}'::jsonb)
              FROM unnest(ARRAY['one','two']) t;
            INSERT INTO feedback(id,tenant_id,task,input_text,training_until)
            VALUES ('1','one','rewrite','eligible',now()+interval '1 day'),
              ('2','two','rewrite','other tenant',now()+interval '1 day'),
              ('3','one','rewrite','expired',now()),
              ('4','one','rewrite','private',NULL),
              ('5','one','other','other task',now()+interval '1 day');
            """)

            async def export(tenant):
                return await export_feedback_jsonl(
                    database_url=url, tenant_id=tenant, task="rewrite", output_root=root
                )

            first = await export("one")
            second = await export("two")
            assert (
                first != second and json.loads(first.read_text())["input"] == "eligible"
            )
            assert json.loads(second.read_text())["input"] == "other tenant"
            await db.execute(
                "UPDATE tenant_policies SET policy_json=policy_json-'features' WHERE tenant_id='one'"
            )
            assert not (await export("one")).read_bytes()
            assert second.read_bytes()
            await db.execute("""UPDATE tenant_policies SET policy_json=jsonb_set(
                policy_json,'{features,training_feedback}','false') WHERE tenant_id='two'""")
            assert not (await export("two")).read_bytes()
        finally:
            await db.close()
    print("Scoped training feedback and withdrawal passed")


if __name__ == "__main__":
    asyncio.run(main())
