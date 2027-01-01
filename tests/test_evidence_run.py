"""Exercise the public export boundary with isolated synthetic workspaces."""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from examples import evidence_run as trace

ROOT = Path(__file__).resolve().parents[1]


class EvidenceRunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(trace.Transport, "complete", side_effect=AssertionError("No model allowed")):
            cls.pack = trace.collect()
        cls.rows = {r["id"]: r for r in cls.pack["cases"]}

    def test_profile_is_explicit_and_does_not_count_scripts_as_inference(self):
        self.assertEqual(self.pack["profile"], "offline")
        self.assertIsNone(self.pack["build"]["model_sha256"])
        self.assertTrue(all(not r["model_calls"] and r["model"] is None for r in self.rows.values()))
        self.assertEqual({r["id"] for r in self.rows.values() if r["script_calls"]},
                         {"material", "stale"})

    def test_observations_have_no_self_assigned_grades_or_private_paths(self):
        self.assertNotIn(str(ROOT).lower(), json.dumps(self.pack, ensure_ascii=False).lower())
        self.assertNotIn("muse-evidence-", json.dumps(self.pack))
        self.assertEqual(list(self.rows), [r["id"] for r in trace.INPUTS])
        self.assertEqual(len(self.rows), 10)
        for row in self.rows.values():
            self.assertFalse({"passed", "ok", "expected", "settings", "history", "api_key"}.intersection(row))

    def test_tool_returns_are_from_the_previous_round(self):
        body = self.rows["material"]
        self.assertEqual(body["rounds"][1]["returned"], [body["tools"][0]["output"]])
        self.assertEqual(body["rounds"][2]["returned"], [body["tools"][1]["output"]])
        self.assertEqual(body["tools"][1]["output"]["result"], "1863")

    def test_disk_receipt_and_approval_are_observed_separately(self):
        row = self.rows["edited"]
        self.assertEqual(row["files"][0]["body"], trace.FINAL)
        self.assertNotEqual(row["approvals"][0]["body"], trace.FINAL)
        self.assertEqual(row["approvals"][0]["approved_body"], trace.FINAL)
        digest = hashlib.sha256(trace.FINAL.encode()).hexdigest()
        for name in ("files", "receipts", "operations"):
            self.assertEqual(len(row[name]), 1)
            self.assertEqual(row[name][0]["sha256"], digest)
        self.assertEqual(row["operations"][0]["id"], row["approvals"][0]["id"])

    def test_only_one_case_leaves_a_file(self):
        for key, row in self.rows.items():
            if key != "edited":
                self.assertEqual((row["operations"], row["files"], row["receipts"]), ([], [], []))
        self.assertIn("被移除", self.rows["stale"]["approvals"][0]["blocked"])
        self.assertEqual(["write-io-error"], self.rows["io-error"]["faults"])

    def test_model_profile_never_silently_downgrades(self):
        with patch.object(trace.Local, "ready", return_value=False), self.assertRaises(SystemExit):
            trace.collect(qwen=True)
        with patch.object(trace.Local, "ready", return_value=True), patch.object(trace, "digest", return_value="bad"):
            with self.assertRaises(SystemExit):
                trace.collect(qwen=True)

    def test_public_record_inputs_and_versions_match_current_program(self):
        for profile in ("qwen", "offline"):
            p = json.loads((ROOT / f"docs/results/evidence-{profile}.json").read_text(encoding="utf8"))
            self.assertEqual(p["profile"], profile)
            self.assertEqual(p["suite"], trace.SUITE)
            self.assertEqual(p["schema"], trace.SCHEMA)
            self.assertEqual(p["build"]["policy"], trace.POLICY_HASH)
            self.assertEqual(p["build"]["prompts"], trace.PROMPT_HASH)
            self.assertEqual(p["build"]["version"], trace.VERSION)
            self.assertEqual(p["build"]["model_sha256"], trace.M_HASH if profile == "qwen" else None)
            for x, r in zip(trace.INPUTS, p["cases"], strict=True):
                self.assertEqual((r["id"], r["task"]), (x["id"], x["task"]))
                self.assertEqual([d["body"] for d in r["sources"]], [x["source"]] if x["source"] else [])

    def test_command_does_not_replace_reviewed_output(self):
        with tempfile.TemporaryDirectory() as d:
            name = Path(d) / "existing.json"
            name.write_text("retained", encoding="utf8")
            result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ROOT / "examples/evidence_run.py"),
                                     "--out", str(name)], capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(name.read_text(encoding="utf8"), "retained")


if __name__ == "__main__":
    unittest.main()
