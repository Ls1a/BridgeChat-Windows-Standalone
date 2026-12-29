"""Windows launcher and process detection without accessing real applications."""
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import connections
import platform_win


@unittest.skipUnless(os.name == "nt", "Requires Windows path semantics")
class WorkBuddyWindowsTests(unittest.TestCase):
    launcher = r"E:\Apps and Tools\WorkBuddy\WorkBuddy.exe"

    def test_registry_paths(self):
        exe = self.launcher
        for field, value in (
            ("", exe), ("", f'"{exe}"'),
            ("InstallLocation", str(Path(exe).parent)),
            ("InstallLocation", f'"{Path(exe).parent}"'),
            ("DisplayIcon", exe + ",0"), ("DisplayIcon", f'"{exe}",1'),
        ):
            with self.subTest(field=field, value=value):
                self.assertEqual(connections._workbuddy_path(value, field), Path(exe))

    def test_reject_invalid_registry_paths(self):
        for field, value in (
            ("DisplayIcon", r"\\server\share\WorkBuddy.exe,0"),
            ("InstallLocation", r"E:\Apps\..\Other"),
            ("", r"WorkBuddy\WorkBuddy.exe"),
            ("DisplayIcon", r"E:WorkBuddy.exe,0"),
            ("DisplayIcon", f'"{self.launcher}" --other,0'),
            ("", self.launcher + " --other"),
            ("DisplayIcon", self.launcher + ",0 --other"),
            ("DisplayIcon", r"E:\Apps\versions\5.13.2\WorkBuddy-app.exe,0"),
            ("", r"E:\Apps\Other.exe"),
        ):
            with self.subTest(field=field, value=value):
                self.assertIsNone(connections._workbuddy_path(value, field))

    def test_running_independent_of_launcher_detection(self):
        with mock.patch.object(platform_win, "processes", side_effect=lambda names: set(names)):
            self.assertIn("workbuddy-app.exe", platform_win.active_apps())
        for launcher in ("", self.launcher):
            for process in ("workbuddy.exe", "workbuddy-app.exe"):
                with self.subTest(launcher=launcher, process=process):
                    self.assertTrue(platform_win.is_running("workbuddy", launcher, {process}))
                    self.assertFalse(platform_win.is_running("codex", "", {process}))
            self.assertFalse(platform_win.is_running("workbuddy", launcher, {"codex.exe"}))

    def test_worker_process_is_not_a_launcher(self):
        with mock.patch.object(Path, "is_file", return_value=True), \
                mock.patch.object(platform_win.subprocess, "Popen") as start:
            with self.assertRaises(ValueError):
                platform_win.launch_app("workbuddy", r"E:\Apps\versions\5.13.2\WorkBuddy-app.exe")
            start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
