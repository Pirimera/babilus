"""Read the versioned API description independently of the running app."""

import json
import os
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

import httpx
import yaml
from jsonschema import Draft202012Validator, FormatChecker, ValidationError


class ContractLoader(yaml.SafeLoader):
    """Fail on duplicate paths, operations or response codes before they are overwritten."""

    def construct_mapping(
        self, node: yaml.MappingNode, deep: bool = False
    ) -> dict[Any, Any]:
        mapping = super().construct_mapping(node, deep)
        if len(mapping) != len(node.value):
            raise ValueError(f"Duplicate key in contract mapping at {node.start_mark}")
        return mapping


SPEC = yaml.load(
    (Path(__file__).resolve().parents[2] / "contracts/openapi.yaml").read_text(
        encoding="utf-8"
    ),
    Loader=ContractLoader,
)
OPERATIONS = {
    spec["operationId"]: (method, path, spec)
    for path, item in SPEC["paths"].items()
    for method, spec in item.items()
    if method in {"get", "post", "put", "delete", "patch"}
}


def resolve(node: dict[str, Any]) -> dict[str, Any]:
    if "$ref" not in node:
        return node
    _, _, section, key = node["$ref"].split("/")
    return SPEC["components"][section][key]


def schema_validator(schema: dict[str, Any]) -> Draft202012Validator:
    # Keep local references rooted at the components of the same document.
    return Draft202012Validator(
        {"components": SPEC["components"], "allOf": [schema]},
        format_checker=FormatChecker(),
    )


def validate(schema: dict[str, Any], value: Any) -> None:
    schema_validator(schema).validate(value)


def check_input(spec, request, path):
    body = spec.get("requestBody", {})
    if body.get("required") or request.content:
        validate(
            body["content"]["application/json"]["schema"], json.loads(request.content)
        )
    for parameter in spec.get("parameters", []):
        param = resolve(parameter)
        values = {
            "path": path,
            "query": request.url.params,
            "header": request.headers,
        }[param["in"]]
        name = param["name"]
        if name not in values:
            if param.get("required"):
                raise ValueError("Missing required parameter")
            continue
        value = values[name]
        if param["schema"]["type"] in {"integer", "boolean"}:
            value = json.loads(value)
        validate(param["schema"], value)


def check_output(spec, response, stream):
    status = str(response.status_code)
    assert status in spec["responses"], (spec["operationId"], status)
    expected = resolve(spec["responses"][status])
    if status == "204":
        assert not response.content and "content" not in expected
        return
    media = response.headers["content-type"].split(";")[0]
    assert media in expected["content"], (spec["operationId"], media)
    if stream is not None:
        assert media == "text/event-stream" and stream.startswith("data:")
        payload = stream
    else:
        payload = response.json() if media == "application/json" else response.text
    validate(expected["content"][media]["schema"], payload)
    for key, header in expected.get("headers", {}).items():
        header = resolve(header)
        if key in response.headers:
            raw = response.headers[key]
            validate(
                header["schema"],
                int(raw) if header["schema"]["type"] == "integer" else raw,
            )


# Match static routes before path variables such as /logs/{service}.
ROUTES = [
    (method.upper(), re.compile(re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", template)), spec)
    for method, template, spec in sorted(
        OPERATIONS.values(), key=lambda row: row[1].count("{")
    )
]


def compatibility_probe(operation, request, error):
    """Only the intentional legacy inputs may fall outside the request schema."""
    if operation == "drainQueue":
        return request.url.params.get("leave_maintenance_on") == "yes" and isinstance(
            error, json.JSONDecodeError
        )
    if not isinstance(error, ValidationError):
        return False
    if operation in {"listAuditLog", "exportAuditLog"}:
        return error.validator == "format" and error.instance == request.url.params.get(
            "since"
        )
    if operation == "submitJob":
        return (
            error.validator == "minItems"
            and list(error.path) == ["input_urls"]
            and json.loads(request.content)["job_type"] == " content.enrich "
        )
    if operation == "putTenantPolicy":
        return list(error.path) == ["enabled"] and error.instance == "yes"
    if operation == "validateRoutingPolicy":
        return (
            list(error.path) == ["task_overrides", "text_generate", "max_ms"]
            and error.instance == 0
        )
    return False


def record(response, *, stream=None):
    request = response.request
    for method, pattern, spec in ROUTES:
        if method != request.method or not (
            match := pattern.fullmatch(request.url.path)
        ):
            continue
        operation = spec["operationId"]
        try:
            check_output(spec, response, stream)
        except ValidationError as exc:
            raise AssertionError(
                (
                    operation,
                    response.status_code,
                    list(exc.absolute_path),
                    exc.validator,
                )
            ) from None
        if response.is_success:
            try:
                check_input(spec, request, match.groupdict())
            except (ValidationError, ValueError) as exc:
                if compatibility_probe(operation, request, exc):
                    # These requests cannot satisfy the documented success case.
                    return
                raise AssertionError(
                    (operation, "invalid request", list(getattr(exc, "path", ())))
                ) from None
        if report := os.getenv("BABILUS_CONTRACT_REPORT"):
            with open(report, "a") as f:
                print(
                    operation,
                    response.status_code,
                    response.headers.get("content-type", "-").split(";")[0],
                    file=f,
                )
        return


class ContractClient(httpx.AsyncClient):
    async def request(self, *args, **kwargs):
        response = await super().request(*args, **kwargs)
        record(response)
        return response


def check_coverage():
    seen = defaultdict(set)
    media = defaultdict(set)
    for line in Path(os.environ["BABILUS_CONTRACT_REPORT"]).read_text().splitlines():
        name, status, content_type = line.split()
        media[name, status].add(content_type)
        seen[name].add(int(status))
    missing = []
    for operation, (_, _, spec) in OPERATIONS.items():
        statuses = seen[operation]
        expected = (
            {409}
            if operation == "promoteModel"
            else {int(code) for code in spec["responses"] if code.startswith("2")}
        )
        assert expected, operation
        for status in expected:
            content = resolve(spec["responses"][str(status)]).get("content", {})
            if absent := content.keys() - media[operation, str(status)]:
                missing.append((operation, status, sorted(absent)))
        if spec.get("security"):
            expected.add(401)
        if not expected <= statuses:
            missing.append((operation, "statuses", sorted(expected - statuses)))
        if (
            operation != "getTenantPolicy"
            and ("parameters" in spec or "requestBody" in spec)
            and not statuses & {400, 404, 422}
        ):
            missing.append((operation, "rejection"))
    assert not missing, missing
    print(
        f"{len(seen)} operations, {sum(map(len, seen.values()))} response cases validated"
    )


if __name__ == "__main__":
    check_coverage()
