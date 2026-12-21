"""Compare a live configuration with its lockfile without logging configuration values."""

from __future__ import annotations

import json
from typing import Any

from .core import schema_sha256, verify
from .registry import Resolver


def _changed_fields(
    before: dict[str, Any],
    after: dict[str, Any],
    named: set[str],
    ignored: set[str],
) -> list[str]:
    """Compare JSON types and presence, including absent versus explicit null."""
    changed = set()
    for key in (before.keys() | after.keys()) - ignored:
        if (
            key not in before
            or key not in after
            or json.dumps(before[key], sort_keys=True, allow_nan=False)
            != json.dumps(after[key], sort_keys=True, allow_nan=False)
        ):
            # Only emit field names from the fixed vocabulary.
            changed.add(key if key in named else "other settings")
    return sorted(changed)


def _tools(
    config: dict[str, Any], side: str, findings: list[str]
) -> dict[str, tuple[int, dict[str, Any]]]:
    entries = config.get("tools", [])
    if not isinstance(entries, list):
        findings.append(f"{side}: tools must be an array")
        return {}
    result: dict[str, tuple[int, dict[str, Any]]] = {}
    for index, entry in enumerate(entries):
        name = entry.get("name") if isinstance(entry, dict) else None
        if not isinstance(name, str) or not name.strip():
            findings.append(f"{side} tool {index}: missing or invalid name")
        elif name in result:
            findings.append(f"{side} tool {index}: duplicate name")
        else:
            result[name] = index, entry
    return result


def _schema_change(
    locked: dict[str, Any], live: dict[str, Any], resolver: Resolver | None
) -> str | None:
    expected = locked.get("schema_sha256")
    # produce() can preserve an inline schema without adding a separate pin.
    if "schema" in locked:
        if not isinstance(locked["schema"], dict):
            return "invalid locked schema"
        inline = schema_sha256(locked["schema"])
        if "schema_sha256" in locked and expected != inline:
            return "locked schema hash mismatch"
        expected = inline
    if expected is None and "schema_sha256" not in locked:
        if "schema" in live or "schema_sha256" in live:
            return "schema added"
        return None

    if "schema_sha256" in live and live["schema_sha256"] != expected:
        return "schema hash changed"
    schema = live.get("schema")
    if "schema" not in live and resolver is not None:
        try:
            schema = resolver.resolve_tool_schema(live["name"], live.get("version"))
        except LookupError:
            return "schema unavailable from registry"
    if not isinstance(schema, dict):
        return "schema unavailable or invalid"
    if schema_sha256(schema) != expected:
        return "schema hash changed"
    return None


def drift(
    lockfile: dict[str, Any],
    live_config: dict[str, Any],
    resolver: Resolver | None = None,
) -> list[str]:
    """Return differences and incomplete checks. An empty list means all checks passed."""
    if not verify(lockfile):
        return ["lockfile: missing or mismatched configuration digest"]

    findings = [
        f"configuration: {field} changed"
        for field in _changed_fields(
            lockfile,
            live_config,
            {"harness", "permissions", "policy", "goals"},
            {"model", "tools", "provenance"},
        )
    ]
    old_model, new_model = lockfile.get("model", {}), live_config.get("model", {})
    if not isinstance(old_model, dict) or not isinstance(new_model, dict):
        findings.append("model must be an object")
    elif ("model" in lockfile) != ("model" in live_config):
        findings.append("model presence changed")
    else:
        for field in _changed_fields(
            old_model, new_model, {"provider", "name", "pin", "identity"}, set()
        ):
            findings.append(f"model {field} changed")

    tool_errors: list[str] = []
    locked = _tools(lockfile, "locked", tool_errors)
    live = _tools(live_config, "live", tool_errors)
    if tool_errors:
        return findings + tool_errors
    if ("tools" in lockfile) != ("tools" in live_config):
        findings.append("tools presence changed")
    if locked.keys() == live.keys() and list(locked) != list(live):
        findings.append("tool order changed")
    for name, (index, _) in locked.items():
        if name not in live:
            findings.append(f"locked tool {index}: absent from live config")
    for name, (index, tool) in live.items():
        if name not in locked:
            findings.append(f"live tool {index}: absent from lockfile")
            continue
        _, original = locked[name]
        for field in _changed_fields(
            original, tool, {"version"}, {"name", "schema", "schema_sha256"}
        ):
            findings.append(f"live tool {index}: {field} changed")
        change = _schema_change(original, tool, resolver)
        if change:
            findings.append(f"live tool {index}: {change}")
    return findings
