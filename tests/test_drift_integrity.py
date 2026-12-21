"""Synthetic lockfiles, configuration changes and local registry lookups."""

import copy
import unittest
from unittest.mock import Mock

from agent_lock import FileRegistry, drift, lock, produce, verify

SCHEMA = {"type": "object", "properties": {"query": {"type": "string"}}}


class TestDriftIntegrity(unittest.TestCase):
    def setUp(self):
        self.config = {
            "harness": "offline",
            "permissions": ["read"],
            "goals": ["classify"],
            "policy": {"network": False},
            "model": {
                "name": "demo",
                "provider": "custom",
                "pin": "snapshot",
                "identity": "fixed",
            },
            "tools": [
                {"name": "search", "version": "1", "schema": copy.deepcopy(SCHEMA)}
            ],
        }
        self.locked = lock(self.config, generated_by="test")

    def test_policy_and_configuration_fields(self):
        for field, value in (
            ("permissions", ["read", "write"]),
            ("harness", "other"),
            ("goals", []),
            ("policy", {"network": True}),
            ("policy", {"network": 0}),
        ):
            with self.subTest(field=field):
                findings = drift(self.locked, self.config | {field: value})
                self.assertIn(field + " changed", " ".join(findings))
        without_policy = self.config.copy()
        del without_policy["policy"]
        self.assertTrue(drift(self.locked, without_policy))
        self.assertTrue(drift(self.locked, self.config | {"extra": None}))

    def test_model_changes_and_invalid_types(self):
        for field in ("provider", "name", "identity", "pin"):
            with self.subTest(field=field):
                model = self.config["model"] | {field: "other"}
                self.assertEqual(
                    drift(self.locked, self.config | {"model": model}),
                    [f"model {field} changed"],
                )
        for model in (None, [], "unknown"):
            self.assertTrue(drift(self.locked, self.config | {"model": model}))

    def test_removed_and_reordered_tools(self):
        self.assertIn(
            "absent from live config",
            " ".join(drift(self.locked, self.config | {"tools": []})),
        )
        self.config["tools"].append({"name": "second"})
        baseline = lock(self.config, generated_by="test")
        self.config["tools"].reverse()
        self.assertIn("tool order changed", drift(baseline, self.config))

    def test_malformed_or_duplicate_tools_stop_lookups(self):
        resolver = Mock()
        for tools in (
            None,
            {},
            [None],
            [{}],
            [{"name": []}],
            [{"name": "  "}],
            [{"name": "search"}, {"name": "search"}],
        ):
            with self.subTest(tools=tools):
                malformed = self.config | {"tools": tools}
                self.assertTrue(drift(self.locked, malformed, resolver))
                self.assertTrue(
                    drift(
                        produce(malformed, generated_by="test"), self.config, resolver
                    )
                )
        resolver.resolve_tool_schema.assert_not_called()

    def test_inconsistent_baseline_stops_before_resolution(self):
        resolver = Mock()
        for bad in (
            self.config,
            self.locked | {"policy": {}},
            self.locked | {"provenance": None},
        ):
            self.assertFalse(verify(bad))
            self.assertIn("digest", drift(bad, self.config, resolver)[0])
        resolver.resolve_tool_schema.assert_not_called()

    def test_missing_schema_requires_evidence(self):
        live = copy.deepcopy(self.locked)
        del live["tools"][0]["schema"]
        self.assertIn("unavailable", drift(self.locked, live)[0])
        self.assertIn("unavailable", drift(self.locked, live, FileRegistry({}))[0])
        registry = FileRegistry({"tools": {"search": {"schema": SCHEMA}}})
        self.assertEqual(drift(self.locked, live, registry), [])

    def test_inline_schema_without_pin_is_compared(self):
        baseline = produce(self.config, generated_by="test")
        self.assertEqual(drift(baseline, self.config), [])
        self.config["tools"][0]["schema"] = {"type": "array"}
        self.assertIn("schema hash changed", drift(baseline, self.config)[0])

    def test_conflicting_schema_evidence(self):
        config = copy.deepcopy(self.config)
        config["tools"][0]["schema_sha256"] = "stale"
        self.assertIn("schema hash changed", drift(self.locked, config)[0])
        self.assertIn(
            "locked schema hash mismatch",
            drift(produce(config, generated_by="test"), self.config)[0],
        )

    def test_diagnostics_omit_configuration_values(self):
        live = copy.deepcopy(self.config)
        live["tools"][0]["version"] = "PRIVATE_VERSION"
        live["tools"].append({"name": "PRIVATE_TOOL"})
        live["model"]["identity"] = "PRIVATE_MODEL"
        live["PRIVATE_KEY_NAME"] = "PRIVATE_VALUE"
        findings = drift(self.locked, live)
        self.assertEqual(len(findings), 4)
        self.assertNotIn("PRIVATE", str(findings))

    def test_metadata_is_excluded_and_inputs_unchanged(self):
        live = self.config | {"provenance": {"environment": "other"}}
        inputs = copy.deepcopy((self.locked, live))
        self.assertEqual(drift(self.locked, live), [])
        self.assertEqual((self.locked, live), inputs)
