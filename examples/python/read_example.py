"""Print the synthetic model input for one package, without sending a request."""

import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[2] / "capabilities"
examples = {
    f"{p.parents[2].name}.{p.parents[1].name}": p
    for p in root.glob("*/*/examples/input.json")
}
name = sys.argv[1] if len(sys.argv) == 2 else "publishing.brief"
if name not in examples:
    raise SystemExit("Choose one of " + ", ".join(sorted(examples)))
data = json.loads(examples[name].read_text(encoding="utf-8"))
print(json.dumps({"sources": data["sources"]}, ensure_ascii=False, indent=2))
