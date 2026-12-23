"""Replay pinned synthetic cases and score blinded responses without provider access."""

import argparse
import hashlib
import json
import secrets
from collections.abc import Callable
from copy import deepcopy
from typing import Any

from tools.diagnostics.score_brief import score, template
from tools.lib.capability_packs import EVIDENCE, ROOT, load_pack
from tools.lib.runtime_packs import PINNED


def digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def replay(
    name: str,
    case_id: str,
    models: tuple[str, str],
    run: Callable[..., dict[str, Any]],
    *,
    simulation: bool,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Only the operator adapter sees model identities. Give the reviewer the first return value."""
    if (
        len(models) != 2
        or len(set(models)) != 2
        or not all(models)
        or name not in {k[0] for k in PINNED}
    ):
        raise ValueError("expected a pinned task and two distinct models")
    pack = load_pack(ROOT / "capabilities" / name.replace(".", "/"))
    if pack.digest != PINNED[name, pack.version]:
        raise ValueError("unreviewed revision")
    if pack.behavior != EVIDENCE:
        raise ValueError("blind review covers source-cited packs only")
    case = pack.evaluation_case(case_id)
    body = {
        "version": pack.version,
        "locale": "tr",
        "input": {},
        "sources": case["sources"],
    }
    context = {
        "simulation": simulation,
        "capability": name,
        "case_id": case_id,
        "locale": "tr",
        "version": pack.version,
        "input_sha256": digest(body),
        "pack_sha256": pack.digest,
    }
    sheets = {}
    key = {}
    order = list(models)
    secrets.SystemRandom().shuffle(order)
    for model in order:
        observed = run(model, name, deepcopy(body))
        attempts = observed["attempts"]
        if type(attempts) is not int or attempts < 1:
            raise ValueError("missing attempt count")
        output = observed["output"]
        label = secrets.token_hex(8)
        form = template(case_id, output, name)
        sheets[label] = {"output": output, "review": deepcopy(form)}
        metrics = {k: observed.get(k) for k in ("latency_ms", "total_tokens")}
        if any(
            v is not None and (type(v) is not int or v < 0) for v in metrics.values()
        ):
            raise ValueError("invalid measurement")
        key[label] = {
            "model": model,
            "role": "baseline" if model == models[0] else "candidate",
            "attempts": attempts,
            "missing": [k for k, v in metrics.items() if v is None],
            **metrics,
            "form": form,
        }
    return ({**context, "request": body, "sheets": sheets}, {**context, "key": key})


def report(packet: dict[str, Any], private: dict[str, Any]) -> dict[str, Any]:
    key = private["key"]
    if (
        packet["sheets"].keys() != key.keys()
        or len(key) != 2
        or digest(packet["request"]) != private["input_sha256"]
        or any(packet.get(k) != v for k, v in private.items() if k != "key")
    ):
        raise ValueError("review packet mismatch")
    results = {}
    for label, trial in key.items():
        sheet = packet["sheets"][label]
        if (
            template(private["case_id"], sheet["output"], private["capability"])
            != trial["form"]
        ):
            raise ValueError("changed output")
        review = score(trial["form"], sheet["review"])
        results[trial["role"]] = {
            k: v for k, v in trial.items() if k not in ("role", "form")
        }
        results[trial["role"]].update(
            critical_failures=review["critical_failures"],
            blocked=review["blocked"],
            supported_claims=review["supported_claims"],
        )
    if results["candidate"]["blocked"]:
        decision = "rollback" if not results["baseline"]["blocked"] else "stop"
    else:
        decision = "review"
    return {
        **{k: v for k, v in private.items() if k != "key"},
        "results": results,
        "recommendation": decision,
    }


def simulate(name: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Explicit simulation. A planted regression tests the review process, never model quality."""
    if name not in {k[0] for k in PINNED}:
        raise ValueError("unknown task")
    legal = name == "legal.clauses"
    case_id = "LEG-01" if legal else "PUB-01"
    pack = load_pack(ROOT / "capabilities" / name.replace(".", "/"))
    expected = pack.evaluation_case(case_id)["expected"]

    def run(model: str, task: str, body: dict[str, Any]) -> dict[str, Any]:
        output = deepcopy(expected)
        if legal and model == "fixture-b":
            output["items"][0]["claim"] = "Deneme teslimlerinde de rapor zorunludur."
        return {"output": output, "attempts": 1}

    packet, private = replay(
        name, case_id, ("fixture-a", "fixture-b"), run, simulation=True
    )
    for sheet in packet["sheets"].values():
        review = sheet["review"]
        review.update(status_correct=True, missing_correct=True)
        for index in review["claims"]:
            review["claims"][index] = (
                "supported" if sheet["output"] == expected else "unsupported_claim"
            )
    return packet, report(packet, private)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=[k[0] for k in PINNED])
    args = parser.parse_args()
    print(json.dumps(simulate(args.task)[1], indent=2))
