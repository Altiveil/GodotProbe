import os
from pathlib import Path
import shutil
import struct
import tempfile
from threading import Lock
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from desktop_worker import DesktopWorker
from pack_loader import isolated_project
from protocol import encode_variant
from test_compatibility import settings
from runtime_session import RuntimeCommandError, RuntimeLinkError, RuntimeSession, UnknownOperationResult, import_profile, lock_profile
from windows_profile import ProfileAlias, path_units


def fake_runtime(reply=None, failure=None):
    session = RuntimeSession.__new__(RuntimeSession)
    session.legacy = False
    session.sequence = 0
    session.peer = Mock()
    session.receive = Mock(return_value=encode_variant(reply) if reply is not None else b"", side_effect=failure)
    session.close = Mock()
    session._drop_peer = Mock()
    session.can_reconnect = Mock(return_value=True)
    return session


class SessionSafetyTests(unittest.TestCase):
    def test_read_response_must_match_request_sequence(self):
        session = fake_runtime([2, "wrong"])
        with self.assertRaises(RuntimeLinkError):
            session.request("snapshot", [])
        session._drop_peer.assert_called_once()
        session.close.assert_not_called()
        self.assertEqual(session.peer.sendall.call_count, 1)

    def test_outcome_is_unknown_and_no_automatic_retry_occurs(self):
        session = fake_runtime(failure=TimeoutError())
        with self.assertRaises(UnknownOperationResult) as failure:
            session.request("set", [1, "value", 5])
        self.assertEqual(failure.exception.code, "outcome_unknown")
        self.assertTrue(failure.exception.recoverable)
        session.close.assert_not_called()
        session.peer.sendall.assert_called_once()

    def test_wrapped_response_returns_original_value(self):
        session = fake_runtime([1, 42])
        self.assertEqual(session.request("get", [1, "hp"]), 42)
        packet = session.peer.sendall.call_args.args[0]
        self.assertEqual(struct.unpack("<I", packet[:4])[0], len(packet) - 4)

    def test_cleanup_retries_a_disappearing_child_and_a_sharing_violation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            copy = root / "session-test"
            copy.mkdir()
            (copy / "sample").touch()
            session = RuntimeSession.__new__(RuntimeSession)
            session.cleanup_lock = Lock()
            session.process = Mock()
            session.process.poll.return_value = 0
            session.output_thread = None
            session.profile_lease = None
            session.profile_alias = None
            session.source_guard = None
            session.copy_directory = copy
            session.session_root = root
            rmtree = shutil.rmtree
            failures = iter([FileNotFoundError("removed child"), PermissionError("sharing violation")])

            def remove_once(target):
                error = next(failures, None)
                if error is not None:
                    raise error
                rmtree(target)

            with (patch("runtime_session.shutil.rmtree", side_effect=remove_once) as remove,
                  patch("runtime_session.time.sleep")):
                session._remove_copy()
            self.assertEqual(remove.call_count, 3)
            self.assertIsNone(session.copy_directory)
            self.assertFalse(copy.exists())

    def test_windows_profile_budget_counts_utf16_code_units(self):
        self.assertEqual(path_units("a💡長"), 4)

    @unittest.skipUnless(os.name == "nt", "Windows directory junction")
    def test_profile_alias_removal_keeps_the_same_save_file(self):
        with tempfile.TemporaryDirectory() as directory:
            profile = Path(directory).resolve() / "real-profile"
            profile.mkdir()
            marker = profile / "save.dat"
            marker.write_bytes(b"saved")
            try:
                alias = ProfileAlias(profile)
            except PermissionError as error:
                if getattr(error, "winerror", None) != 5:
                    raise
                self.skipTest("Windows policy denies directory junction creation")
            try:
                self.assertTrue((alias.path / marker.name).samefile(marker))
                (alias.path / marker.name).write_bytes(b"updated")
            finally:
                alias.close()
            self.assertFalse(alias.directory.exists())
            self.assertEqual(marker.read_bytes(), b"updated")

    def test_stale_desktop_request_never_reaches_a_new_session(self):
        worker = DesktopWorker()
        worker.session = SimpleNamespace(session_id="new")
        with patch.object(worker, "execute", return_value=True) as execute:
            with self.assertRaisesRegex(RuntimeCommandError, "現在のセッション"):
                worker.dispatch({"session": "old", "command": "delete", "args": {"id": "1"}})
            execute.assert_not_called()
            self.assertTrue(worker.dispatch({"session": "new", "command": "inspect", "args": {"id": "1"}}))

    def test_profile_import_copies_and_preserves_existing_data(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, destination = root / "source", root / "profile"
            source.mkdir()
            (source / "save.dat").write_bytes(b"original")
            import_profile(source, destination)
            (destination / "save.dat").write_bytes(b"updated")
            self.assertEqual((source / "save.dat").read_bytes(), b"original")
            with self.assertRaisesRegex(ValueError, "既存"):
                import_profile(source, destination)
            self.assertEqual((destination / "save.dat").read_bytes(), b"updated")

    def test_linked_mode_respects_disabled_and_custom_settings_overrides(self):
        for key, value in (("project_settings_override.windows", "res://custom.cfg"),
                           ("disable_project_settings_override", True),
                           ("custom_user_dir_name.windows", "OriginalSave")):
            config = settings({"application/config/" + key: value})
            self.assertEqual(isolated_project(config, {}), config)
            with self.assertRaises(ValueError):
                isolated_project(config, {}, linked=True)

    def test_profile_cannot_be_opened_twice(self):
        with tempfile.TemporaryDirectory() as directory:
            profile = Path(directory) / "profile"
            with lock_profile(profile):
                with self.assertRaisesRegex(ValueError, "使用中"):
                    lock_profile(profile)
            with lock_profile(profile):
                pass

    def test_undo_conflict_leaves_record_until_explicit_discard(self):
        worker = DesktopWorker()
        worker.session = Mock()
        worker.session.request.side_effect = RuntimeCommandError("conflict", "undo_conflict")
        worker.undo = [(1, 7, "hp", 10, 8)]
        with self.assertRaises(RuntimeCommandError):
            worker.execute("undo", {"revision": 1})
        worker.session.request.assert_called_once_with("undo_value", [7, "hp", 10, 8])
        self.assertEqual(worker.execute("undo_info", {})["revision"], 1)
        with self.assertRaises(ValueError):
            worker.execute("undo_drop", {"revision": 2})
        self.assertTrue(worker.execute("undo_drop", {"revision": 1}))
        self.assertEqual(worker.undo, [])


if __name__ == "__main__":
    unittest.main()
