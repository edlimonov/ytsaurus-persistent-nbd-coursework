"""Local tests for the acceptance runner; these do not test YTsaurus itself."""

import importlib.util
from pathlib import Path
import unittest


MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "kt3_smoke.py"
SPEC = importlib.util.spec_from_file_location("kt3_smoke", MODULE_PATH)
smoke = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(smoke)


class SmokeSpecTests(unittest.TestCase):
    def test_single_mount_and_stable_task_name(self):
        first = smoke.single_spec("//tmp/table", "token", False, "", False)
        second = smoke.single_spec("//tmp/table", "token", True, "", False)
        self.assertEqual(first["tasks"].keys(), second["tasks"].keys())
        task = first["tasks"][smoke.TASK_ONE]
        self.assertEqual(task["nbd_mounts"], [{"volume_id": "work", "mount_path": "/slot/sandbox/work"}])
        self.assertNotIn("restrict_porto_place", task)
        self.assertIn("KT3_AT002_OLD_MARKER_FOUND", second["tasks"][smoke.TASK_ONE]["command"])

    def test_two_distinct_devices_with_same_backing_table(self):
        spec = smoke.two_spec("//tmp/table", "token", False, "nbd", True)
        task = spec["tasks"][smoke.TASK_TWO]
        self.assertEqual(set(task["nbd_volumes"]), {"notebooks", "datasets"})
        self.assertEqual(len(task["nbd_mounts"]), 2)
        self.assertEqual(spec["scheduling_tag_filter"], "nbd")
        self.assertTrue(task["restrict_porto_place"])
        self.assertIn("stat -c %d", task["command"])

    def test_invalid_case_never_needs_provisioning(self):
        task = smoke.invalid_spec("//tmp/table", "", False)["tasks"]["nbd_course_invalid"]
        self.assertEqual(task["nbd_mounts"][0]["mount_path"], "/tmp/work")
        self.assertEqual(task["command"], "true")


if __name__ == "__main__":
    unittest.main()
