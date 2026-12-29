#!/usr/bin/env python3
"""Compare reviewed Exa API contracts to a local spec or the public OpenAPI JSON."""
import argparse
import difflib
import json
import os
import ssl
from pathlib import Path
import sys
import urllib.request

URL = "https://api.exa.ai/openapi.json"
BASELINE = Path(__file__).with_name("exa-contract.json")
SCHEMAS = {
    "SearchRequest", "SearchResultsResponse", "SearchResultOutput", "ContentsOptions",
    "ContentsRequest", "SearchDecisionsOutput", "SearchWarningOutput", "SearchNoticeOutput",
    "CreateAgentRunRequest", "AgentEffort", "AgentRun", "AgentRunStatus", "AgentBudget",
    "AgentStopReason", "AgentCostDollars", "AgentRunRequest",
}
ENDPOINTS = {"/search", "/contents", "/agent/runs", "/agent/runs/{id}", "/agent/runs/{id}/stop"}


def shape(obj):
    """Omit presentation changes while retaining constraints, defaults and beta flags."""
    if isinstance(obj, list):
        return [shape(item) for item in obj]
    if not isinstance(obj, dict):
        return obj
    result = {}
    for key, value in obj.items():
        if key in ("properties", "patternProperties"):
            result[key] = {k: shape(v) for k, v in value.items()}
        elif key not in {"description", "title", "examples", "example", "x-mint", "externalDocs"}:
            result[key] = shape(value)
    return result


def contract(doc):
    records = {}
    for name, schema in doc["components"]["schemas"].items():
        if name not in SCHEMAS and not name.startswith("Decision"):
            continue
        records[name] = shape({k: v for k, v in schema.items() if k != "properties"})
        for prop, field in schema.get("properties", {}).items():
            records[f"{name}.{prop}"] = shape(field)
            # Effort restrictions and spending limits are partly prose-only.
            if name == "AgentBudget" or prop in ("browse", "snapshotAsOf"):
                records[f"{name}.{prop}.usage"] = field.get("description", "")
    for path in ENDPOINTS:
        for verb, op in doc["paths"].get(path, {}).items():
            if verb not in ("post", "get"):
                continue
            key = f"{verb.upper()} {path}"
            records[key] = shape({k: op[k] for k in ("parameters", "requestBody", "security") if k in op})
            if path.endswith("/stop"):
                records[key]["usage"] = op.get("description", "")
    return records


def render(records):
    # One line per field keeps CI output focused on the changed contract.
    return "{\n" + ",\n".join(
        "  " + json.dumps(key) + ": " + json.dumps(records[key], sort_keys=True, ensure_ascii=False)
        for key in sorted(records)
    ) + "\n}\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--spec", type=Path, help="Local OpenAPI JSON file")
    source.add_argument("--live", action="store_true", help="Download the public schema without credentials")
    parser.add_argument("--update", action="store_true", help="Write a baseline to review in git diff")
    args = parser.parse_args()
    if args.live:
        context = ssl.create_default_context()
        # Standalone Python on NixOS may have no default CA file.
        bundle = Path("/etc/ssl/certs/ca-certificates.crt")
        if not os.getenv("SSL_CERT_FILE") and not ssl.get_default_verify_paths().cafile and bundle.is_file():
            context.load_verify_locations(cafile=str(bundle))
        with urllib.request.urlopen(URL, timeout=30, context=context) as resp:
            doc = json.load(resp)
    else:
        doc = json.loads(args.spec.read_text(encoding="utf-8"))
    actual = contract(doc)
    if not actual:
        parser.error("Empty API contract")
    current = render(actual)
    if args.update:
        if not SCHEMAS.issubset(actual) or "POST /agent/runs/{id}/stop" not in actual:
            parser.error("Incomplete schema. Review removals before changing the watch list.")
        BASELINE.write_text(current, encoding="utf-8")
        return 0
    before = BASELINE.read_text(encoding="utf-8")
    if before == current:
        print("Exa API contract matches the reviewed baseline.")
        return 0
    sys.stdout.writelines(difflib.unified_diff(
        before.splitlines(True), current.splitlines(True), "reviewed", "upstream"))
    return 1


if __name__ == "__main__":
    sys.exit(main())
