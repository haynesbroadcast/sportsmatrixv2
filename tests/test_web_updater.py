"""Update API uses trusted-LAN confirmation, not a password or arbitrary shell input."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sportsmatrix.server import create_app
from sportsmatrix import updater


class UpdateAPITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.status_patch = patch.object(updater, "STATE", self.root / "update.json")
        self.status_patch.start()
        self.addCleanup(self.status_patch.stop)
        # Simulate one-time systemd/sudoers setup on a non-Pi CI runner.
        self.installed = patch("sportsmatrix.server.Path.is_file", return_value=True)
        self.installed.start()
        self.addCleanup(self.installed.stop)

    def client(self):
        return create_app(self.root / "settings.json").test_client()

    def headers(self):
        return {"Origin": "http://localhost",
                "X-SportsMatrix-Action": "confirm-update"}

    def test_status_enabled_after_one_time_setup(self):
        client = self.client()
        self.assertTrue(client.get("/api/v1/system/update").json["enabled"])

    def test_setup_required(self):
        with patch("sportsmatrix.server.Path.is_file", return_value=False):
            client = self.client()
            self.assertFalse(client.get("/api/v1/system/update").json["enabled"])
            self.assertEqual(client.get("/api/v1/system/update/check").status_code, 503)
            self.assertEqual(client.post("/api/v1/system/update", json={},
                                         headers=self.headers()).status_code, 503)

    def test_local_confirmation_without_password(self):
        client = self.client()
        with patch("sportsmatrix.server.subprocess.run",
                   return_value=SimpleNamespace(returncode=0)) as runner:
            response = client.post("/api/v1/system/update", json={},
                                   headers=self.headers())
            self.assertEqual(response.status_code, 202)
            self.assertEqual(runner.call_args.args[0], [
                "sudo", "-n", "/usr/bin/systemctl", "--no-block",
                "start", "sportsmatrix-v2-update.service"])
            self.assertEqual(client.post("/api/v1/system/update", json={},
                                         headers=self.headers()).status_code, 409)
            self.assertEqual(runner.call_count, 1)

    def test_cross_site_request_and_missing_header_rejected(self):
        client = self.client()
        self.assertEqual(client.post("/api/v1/system/update", json={}).status_code, 403)
        self.assertEqual(client.post("/api/v1/system/update", json={},
                         headers={"Origin": "http://evil.example",
                                  "X-SportsMatrix-Action": "confirm-update"}).status_code, 403)
        self.assertEqual(client.post("/api/v1/system/update", json={},
                         headers={"Origin": "http://localhost"}).status_code, 403)
        self.assertEqual(client.post("/api/v1/system/update", json={},
                         headers={"Origin": "http://localhost",
                                  "X-SportsMatrix-Action": "confirm-update"},
                         base_url="http://attacker.example").status_code, 403)

    def test_local_network_ip_and_mdns_host_allowed(self):
        from sportsmatrix.server import create_app
        with patch("sportsmatrix.server.subprocess.run",
                   return_value=SimpleNamespace(returncode=0)):
            for host in ("192.168.1.40", "sportsmatrix-lab.local"):
                with self.subTest(host=host):
                    updater.write_status("idle", "Ready")
                    client = create_app(self.root / "settings.json").test_client()
                    response = client.post("/api/v1/system/update", json={},
                        headers={"Origin": "http://" + host,
                                 "X-SportsMatrix-Action": "confirm-update"},
                        base_url="http://" + host)
                    self.assertEqual(response.status_code, 202)

    def test_arbitrary_branch_rejected(self):
        response = self.client().post("/api/v1/system/update",
            json={"branch": "main"}, headers=self.headers())
        self.assertEqual(response.status_code, 400)

    def test_service_start_failure_is_reported(self):
        with patch("sportsmatrix.server.subprocess.run",
                   return_value=SimpleNamespace(returncode=1, stderr="not permitted",
                                                stdout="")):
            response = self.client().post("/api/v1/system/update", json={},
                                          headers=self.headers())
            self.assertEqual(response.status_code, 503)
            self.assertEqual(updater.read_status()["phase"], "failed")

    def test_check_endpoint_uses_fixed_channel(self):
        with patch("sportsmatrix.updater.check_latest",
                   return_value={"available": True, "current_commit": "abc",
                                 "latest_commit": "def", "channel": "preview"}):
            result = self.client().get("/api/v1/system/update/check")
            self.assertTrue(result.json["available"])
            self.assertEqual(result.json["channel"], "preview")

    def test_control_room_shows_update_controls(self):
        html = self.client().get("/").get_data(as_text=True)
        self.assertIn("UPDATE FIRMWARE", html)
        self.assertIn("CHECK FOR UPDATES", html)
        self.assertIn("X-SportsMatrix-Action", html)
        self.assertNotIn("X-SportsMatrix-Update-Token", html)
        self.assertNotIn("update password", html.lower())
        self.assertIn("loadUpdateStatus", html)


class UpdateWorkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        patches = [patch.object(updater, name, self.root / filename)
                   for name, filename in (
                       ("ROOT", "project"), ("STATE", "status.json"),
                       ("LOCK", "update.lock"), ("LOG", "update.log"))]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def test_refuses_unapproved_remote(self):
        with patch.object(updater, "run", return_value="https://github.com/other/repo"):
            with self.assertRaises(updater.UpdateError):
                updater.check_remote()

    def test_no_update_leaves_git_checkout_untouched(self):
        old = "a" * 40
        def command(args, timeout=45):
            if args[:3] == ["git", "remote", "get-url"]:
                return "https://github.com/haynesbroadcast/sportsmatrixv2.git"
            if args[:3] == ["git", "status", "--porcelain"]:
                return ""
            if args[:3] == ["git", "rev-parse", "HEAD"]:
                return old
            if args[:3] == ["git", "rev-parse", updater.TRACKING]:
                return old
            return ""
        with patch.object(updater, "run", side_effect=command) as runner:
            self.assertEqual(updater.apply_update(), 0)
            self.assertEqual(updater.read_status()["phase"], "current")
            self.assertFalse(any("merge" in c.args[0] for c in runner.call_args_list))

    def test_dirty_checkout_is_not_modified(self):
        def command(args, timeout=45):
            if args[:3] == ["git", "remote", "get-url"]:
                return "git@github.com:haynesbroadcast/sportsmatrixv2.git"
            if args[:3] == ["git", "status", "--porcelain"]:
                return " M output/virtual_live.png"
            return ""
        with patch.object(updater, "run", side_effect=command) as runner:
            self.assertEqual(updater.apply_update(), 1)
            self.assertEqual(updater.read_status()["phase"], "failed")
            self.assertFalse(any("fetch" in c.args[0] for c in runner.call_args_list))

    def test_failed_tests_restore_previous_commit(self):
        old, new = "a" * 40, "b" * 40
        commands = []
        def command(args, timeout=45):
            commands.append(args)
            if args[:3] == ["git", "remote", "get-url"]:
                return "https://github.com/haynesbroadcast/sportsmatrixv2"
            if args[:3] == ["git", "status", "--porcelain"]:
                return ""
            if args[:3] == ["git", "rev-parse", "HEAD"]:
                return old
            if args[:3] == ["git", "rev-parse", updater.TRACKING]:
                return new
            if "unittest" in args:
                raise updater.UpdateError("Unit tests failed")
            return ""
        with patch.object(updater, "run", side_effect=command):
            self.assertEqual(updater.apply_update(), 1)
        self.assertIn(["git", "reset", "--hard", old], commands)
        self.assertIn(updater.WORKER_RESTART, commands)
        self.assertIn(updater.WEB_RESTART, commands)
        self.assertEqual(updater.read_status()["phase"], "failed")

    def test_success_tests_before_restart(self):
        old, new = "a" * 40, "b" * 40
        commands = []
        def command(args, timeout=45):
            commands.append(args)
            if args[:3] == ["git", "remote", "get-url"]:
                return "https://github.com/haynesbroadcast/sportsmatrixv2.git"
            if args[:3] == ["git", "status", "--porcelain"]:
                return ""
            if args[:3] == ["git", "rev-parse", "HEAD"]:
                return old
            if args[:3] == ["git", "rev-parse", updater.TRACKING]:
                return new
            return ""
        with patch.object(updater, "run", side_effect=command):
            self.assertEqual(updater.apply_update(), 0)
        tests = next(i for i, c in enumerate(commands) if "unittest" in c)
        self.assertLess(tests, commands.index(updater.WORKER_RESTART))
        self.assertLess(commands.index(updater.WORKER_RESTART),
                        commands.index(updater.WEB_RESTART))
        self.assertEqual(updater.read_status()["phase"], "success")


if __name__ == "__main__":
    unittest.main()
