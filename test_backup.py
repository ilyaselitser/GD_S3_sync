import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import backup


class TestBackupScript(unittest.TestCase):
    def test_format_bytes(self):
        self.assertEqual(backup.format_bytes(500), "500.00 B")
        self.assertEqual(backup.format_bytes(1024), "1.00 KB")
        self.assertEqual(backup.format_bytes(1048576), "1.00 MB")
        self.assertEqual(backup.format_bytes(1073741824), "1.00 GB")

    def test_parse_rclone_log(self):
        with tempfile.NamedTemporaryFile("w+", delete=False) as tmp:
            tmp.write("2026/11/28 10:00:00 INFO  : file1.txt: Copied (new)\n")
            tmp.write("2026/11/28 10:00:01 WARNING : rate limit exceeded, retrying\n")
            tmp.write("2026/11/28 10:00:02 ERROR : file2.txt: Failed to copy: permission denied\n")
            tmp.flush()
            log_path = Path(tmp.name)

        try:
            summary = backup.parse_rclone_log(log_path)
            self.assertEqual(summary["error_count"], 1)
            self.assertEqual(summary["warning_count"], 1)
            self.assertEqual(len(summary["transferred"]), 1)
            self.assertIn("Failed to copy", summary["errors"][0])
            self.assertIn("rate limit exceeded", summary["warnings"][0])
        finally:
            if log_path.exists():
                os.unlink(log_path)

    def test_generate_reports(self):
        folder_results = [
            {
                "name": "Docs",
                "drive_path": "gdrive:Docs",
                "s3_path": "s3:bucket/Docs",
                "status": "SUCCESS",
                "drive_before": {"count": 100, "bytes": 50000000},
                "drive_after": {"count": 105, "bytes": 52000000},
                "s3_before": {"count": 95, "bytes": 48000000},
                "s3_after": {"count": 105, "bytes": 52000000},
                "errors": [],
                "warnings": [],
                "error_count": 0,
                "warning_count": 0,
            },
            {
                "name": "Media",
                "drive_path": "gdrive:Media",
                "s3_path": "s3:bucket/Media",
                "status": "WARNING",
                "drive_before": {"count": 50, "bytes": 100000000},
                "drive_after": {"count": 50, "bytes": 100000000},
                "s3_before": {"count": 45, "bytes": 90000000},
                "s3_after": {"count": 50, "bytes": 100000000},
                "errors": [],
                "warnings": ["Low bandwidth warning"],
                "error_count": 0,
                "warning_count": 1,
            },
        ]

        text_rep, html_rep = backup.generate_reports(
            folder_results=folder_results,
            overall_status="WARNING",
            total_duration_secs=45.2,
            mode="sync",
            is_dry_run=False,
        )

        self.assertIn("Docs", text_rep)
        self.assertIn("100 -> 105", text_rep)
        self.assertIn("95 -> 105 (+10)", text_rep)
        self.assertIn("Docs", html_rep)
        self.assertIn("Google Drive &rarr; S3 Backup Report", html_rep)
        self.assertIn("Low bandwidth warning", html_rep)

    @patch("subprocess.run")
    def test_get_remote_folder_size_success(self, mock_run):
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.stdout = '{"count": 42, "bytes": 1048576}'
        mock_proc.stderr = ""
        mock_run.return_value = mock_proc

        result = backup.get_remote_folder_size("rclone", "gdrive:MyFolder")
        self.assertEqual(result["count"], 42)
        self.assertEqual(result["bytes"], 1048576)
        self.assertIsNone(result["error"])

    @patch("subprocess.run")
    def test_get_remote_folder_size_not_found(self, mock_run):
        mock_proc = MagicMock()
        mock_proc.returncode = 3
        mock_proc.stdout = ""
        mock_proc.stderr = "directory not found"
        mock_run.return_value = mock_proc

        result = backup.get_remote_folder_size("rclone", "s3:bucket/new_folder")
        self.assertEqual(result["count"], 0)
        self.assertEqual(result["bytes"], 0)
        self.assertIsNone(result["error"])


    @patch("backup.send_email_report")
    @patch("backup.run_command")
    def test_main_execution(self, mock_run, mock_email):
        # Mock size queries and sync
        def mock_cmd_side_effect(cmd, timeout=None):
            if "size" in cmd:
                return 0, '{"count": 10, "bytes": 20480}', ""
            elif "sync" in cmd:
                return 0, "", ""
            return 0, "", ""

        mock_run.side_effect = mock_cmd_side_effect
        mock_email.return_value = (True, "Sent")

        test_config = {
            "mode": "sync",
            "folders": [
                {
                    "name": "TestFolder",
                    "drive_path": "gdrive:Test",
                    "s3_path": "s3:bucket/Test",
                    "enabled": True
                }
            ]
        }
        with tempfile.NamedTemporaryFile("w+", delete=False) as tmp_cfg:
            json.dump(test_config, tmp_cfg)
            tmp_cfg.flush()
            cfg_path = tmp_cfg.name

        try:
            with patch("sys.argv", ["backup.py", "--config", cfg_path, "--dry-run"]):
                exit_code = backup.main()
                self.assertEqual(exit_code, 0)
                # Verify that size was called 4 times (pre drive, pre s3, post drive, post s3)
                # and sync called once
                self.assertEqual(mock_run.call_count, 5)
        finally:
            if os.path.exists(cfg_path):
                os.unlink(cfg_path)

    def test_load_dotenv(self):
        with tempfile.NamedTemporaryFile("w+", delete=False) as tmp:
            tmp.write("# Test comment\n")
            tmp.write("TEST_KEY_ONE=value1\n")
            tmp.write("TEST_KEY_TWO='value with spaces'\n")
            tmp.write("TEST_KEY_THREE=\"quoted_value\"\n")
            tmp.flush()
            env_file = Path(tmp.name)

        try:
            # Ensure keys don't exist
            for k in ["TEST_KEY_ONE", "TEST_KEY_TWO", "TEST_KEY_THREE"]:
                os.environ.pop(k, None)

            backup.load_dotenv(env_file)
            self.assertEqual(os.environ.get("TEST_KEY_ONE"), "value1")
            self.assertEqual(os.environ.get("TEST_KEY_TWO"), "value with spaces")
            self.assertEqual(os.environ.get("TEST_KEY_THREE"), "quoted_value")
        finally:
            if env_file.exists():
                os.unlink(env_file)
            for k in ["TEST_KEY_ONE", "TEST_KEY_TWO", "TEST_KEY_THREE"]:
                os.environ.pop(k, None)

    @patch("backup.send_email_report")
    @patch("backup.run_command")
    def test_unicode_folder_paths(self, mock_run, mock_email):
        mock_proc = (0, '{"count": 5, "bytes": 1024}', "")
        mock_run.return_value = mock_proc
        mock_email.return_value = (True, "Sent")

        test_config = {
            "mode": "sync",
            "folders": [
                {
                    "name": "Photos_Илюша",
                    "drive_path": "myGD:/Photos/Илюша_BigDisk/",
                    "s3_path": "s3-photos-uploader:oi-photos/Ilya_Jr/",
                    "enabled": True,
                }
            ],
        }
        with tempfile.NamedTemporaryFile("w+", delete=False) as tmp_cfg:
            json.dump(test_config, tmp_cfg)
            tmp_cfg.flush()
            cfg_path = tmp_cfg.name

        try:
            with patch("sys.argv", ["backup.py", "--config", cfg_path, "--dry-run"]):
                exit_code = backup.main()
                self.assertEqual(exit_code, 0)
        finally:
            if os.path.exists(cfg_path):
                os.unlink(cfg_path)


if __name__ == "__main__":
    unittest.main()


