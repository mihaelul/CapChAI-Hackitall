import json
import re
import unittest
from pathlib import Path

EXT = Path(__file__).resolve().parents[2] / "extension"


def read(name):
    return (EXT / name).read_text(encoding="utf-8")


class ExtensionProperties(unittest.TestCase):
    def test_cap_010_gate_message_listener_checks_origin(self):
        src = read("content.js")
        self.assertRegex(src, r"e\.origin\s*!==|origin\s*===\s*EXT_ORIGIN|\.origin\s*!==")

    def test_cap_010_gate_posts_with_explicit_target_origin(self):
        src = read("gate.js")
        self.assertNotRegex(src, r"postMessage\([^)]*,\s*'\*'\s*\)")

    @unittest.expectedFailure
    def test_cap_011_war_uses_dynamic_url(self):
        manifest = json.loads(read("manifest.json"))
        for entry in manifest.get("web_accessible_resources", []):
            self.assertTrue(entry.get("use_dynamic_url"), entry)

    def test_cap_007_security_settings_can_be_locked_by_managed_policy(self):
        manifest = json.loads(read("manifest.json"))
        self.assertIn("managed_schema", manifest.get("storage", {}))

    @unittest.expectedFailure
    def test_cap_007_failure_counter_not_only_client_side(self):
        src = read("gate.js")
        self.assertIsNone(re.search(r"chrome\.storage\.local\.set\(\{\s*gateFailures", src))


if __name__ == "__main__":
    unittest.main(verbosity=2)
