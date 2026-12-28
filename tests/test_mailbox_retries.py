import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from ntu_mail_forward.cli import run
from ntu_mail_forward.config import AccountConfig


class MailboxRetryTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.account = AccountConfig(
            name="test", mail_user="test", mail_password="test",
            forward_to="test@example.invalid",
            state_file=root / "state.json", audit_csv=root / "audit.csv",
        )
        self.connect = self.enterContext(patch("ntu_mail_forward.cli.connect_pop3"))
        self.sleep = self.enterContext(patch("time.sleep"))
        self.enterContext(patch("ntu_mail_forward.cli.load_settings_file", return_value=[self.account]))
        self.output = self.enterContext(redirect_stdout(StringIO()))

    def execute(self, mode):
        with patch("sys.argv", ["cli", mode]):
            return run()

    def test_last_retry_recovers_without_failure(self):
        broken = Mock()
        broken.uidl.side_effect = TimeoutError("timed out")
        healthy = Mock()
        healthy.uidl.return_value = (b"+OK", [], 0)
        self.connect.side_effect = [TimeoutError(), ConnectionResetError(), broken, healthy]
        self.assertEqual(self.execute("--audit-forward"), 0)
        broken.close.assert_called_once()
        healthy.quit.assert_called_once()
        self.assertEqual(self.sleep.call_count, 3)

    def test_persistent_timeout_fails_after_three_retries(self):
        self.connect.side_effect = TimeoutError("timed out")
        self.assertEqual(self.execute("--cleanup-expired"), 1)
        self.assertEqual(self.connect.call_count, 4)
        self.assertEqual(self.sleep.call_count, 3)
        self.assertIn("3/3", self.output.getvalue())

    def test_cleanup_quit_timeout_is_not_replayed(self):
        session = self.connect.return_value
        session.uidl.return_value = (b"+OK", [], 0)
        session.quit.side_effect = TimeoutError("timed out")
        self.assertEqual(self.execute("--cleanup-expired"), 1)
        self.connect.assert_called_once()
        session.close.assert_called_once()
        self.sleep.assert_not_called()

    def test_manual_preview_fails_without_delay(self):
        self.connect.side_effect = TimeoutError("timed out")
        self.assertEqual(self.execute("--dry-run"), 1)
        self.connect.assert_called_once()
        self.sleep.assert_not_called()
