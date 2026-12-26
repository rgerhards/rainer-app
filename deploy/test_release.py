"""Offline release rehearsal. No SSH, Docker, real CA or database."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

import release

OLD = "1" * 40
NEW = "2" * 40
REAL_POPEN = subprocess.Popen
STUBS = r"""
docker() {
    case "$*" in
        *Config.Labels*) echo "$OLD" ;;
        inspect*) echo "true local/rainer-app:$(cat version)" ;;
        "compose up"*)
            echo "start $RAINER_APP_VERSION" >> events
            echo "$RAINER_APP_VERSION" > version
            ;;
        *pg_dump*) echo "$*" > dump-command; echo dump >> backup-events; echo dump ;;
        *pg_restore*) echo restore >> backup-events; cat >/dev/null; test "$FAIL" != backup ;;
        *sha256sum*) echo "$apk" ;;
        *migrate*)
            echo "$*" >> migrations
            [[ $FAIL != migration || $* != *--noinput* ]] &&
                [[ $FAIL != pending || $* != *--check* ]]
            ;;
    esac
}
curl() {
    case "$*" in
        *anmeldung*) echo 'data-webauthn="login"' > "$ctx/login-response" ;;
        */static/*)
            echo asset >> events
            test "$FAIL" != asset || return 1
            echo asset
            ;;
        */daten/*) echo 401 ;;
        *) echo 302 ;;
    esac
}
"""
ROLLING_STUBS = r"""
bridge_enable() { echo "resume" >> events; }
bridge_up() {
    echo "bridge up" >> events
    test "$FAIL" != bridge
}
bridge_down() {
    echo "bridge down $(cat .env)" >> events
}
direct_check() {
    if [[ $# != 0 ]]; then return 0; fi
    echo "direct $(cat version)" >> events
    [[ $FAIL != direct || $(cat version) == "${OLD:0:12}" ]]
}
"""


class Rehearsal(unittest.TestCase):
    def run_case(self, fail="", mode="apply", recent_backups=None):
        import shlex
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            backups = root / "backups"
            backups.mkdir()
            for i, folder in enumerate(("release-aaaaaaaa", "release-bbbbbbbb", "postimport-cccccccc")):
                path = backups / folder
                path.mkdir()
                (path / "database.dump").write_text("full")
                if folder.startswith("postimport"):
                    continue
                (path / "deploy-no-google-health.dump").write_text("old")
                os.utime(path / "deploy-no-google-health.dump", (i, i))
            config = backups / "release-aaaaaaaa" / "app.env"
            config.write_text("test")
            if recent_backups is not None:
                oldest = config.parent / "deploy-no-google-health.dump"
                newest = backups / "release-bbbbbbbb/deploy-no-google-health.dump"
                now = time.time()
                os.utime(newest, (now, now))
                if recent_backups == "missing":
                    oldest.unlink()
                elif recent_backups == "empty":
                    oldest.write_bytes(b"")
                elif recent_backups == "partial":
                    oldest.rename(oldest.with_suffix(".partial"))
                elif recent_backups == "symlink":
                    oldest.unlink()
                    oldest.symlink_to(backups / "postimport-cccccccc/database.dump")
                elif recent_backups == "symlink-directory":
                    oldest.unlink()
                    (backups / "release-dddddddd").symlink_to(
                        backups / "postimport-cccccccc", target_is_directory=True
                    )
                elif recent_backups == "stale":
                    os.utime(newest, (now - 86460, now - 86460))
                elif recent_backups == "future":
                    os.utime(newest, (now + 3600, now + 3600))
                elif recent_backups == "fresh":
                    third = backups / "release-dddddddd"
                    third.mkdir()
                    (third / "deploy-no-google-health.dump").write_text("extra")
                    os.utime(third / "deploy-no-google-health.dump", (0, 0))
            (root / ".env").write_text("RAINER_APP_VERSION=" + OLD[:12] + "\n")
            (root / "version").write_text(OLD[:12])
            (root / "ca.pem").write_text("public")
            (root / "rainer-lunch.apk").write_bytes(b"test")
            (root / "apk.sha256").write_text(release.hashlib.sha256(b"test").hexdigest())

            def fake_git(*args):
                if args[0] == "archive":
                    with release.tarfile.open(args[2].split("=", 1)[1], "w") as tar:
                        for name in ("css/app.css", "accounts/webauthn.js", "js/navigation.js",
                                     "js/map-background.js", "health/training-map.js",
                                     "timeline/detail-map.js", "lunch/lunch.css",
                                     "investments/investments.css"):
                            (root / "asset").write_text("asset\n")
                            tar.add(root / "asset", "static/" + name)
                return NEW

            def local(cmd, **kw):
                remote = shlex.split(cmd[-1])
                command = remote[remote.index("bash"):]
                target = "cd /srv/homeserver-core/system/compose/rainerapp"
                self.assertIn(target, command[2])
                marker = "previous=$(docker inspect"
                self.assertIn(marker, command[2])
                command[2] = "exec 2>release-log\n" + STUBS + command[2].replace(target, "cd .").replace(
                    marker, ROLLING_STUBS + marker, 1
                )
                return REAL_POPEN(command, cwd=root, env=dict(os.environ, OLD=OLD, FAIL=fail), **kw)

            with (patch.object(release, "git", fake_git), patch.object(release.sp, "Popen", local),
                  patch.object(release.sp, "run") as testbench):
                if fail:
                    with self.assertRaises(RuntimeError):
                        release.release(NEW, mode, root)
                else:
                    release.release(NEW, mode, root)
                self.assertEqual(testbench.call_count, int(mode != "plan"))
            expected = OLD if fail or mode == "plan" else NEW
            self.assertEqual((root / "version").read_text().strip(), expected[:12])
            self.assertEqual((root / ".env").read_text().strip(), "RAINER_APP_VERSION=" + expected[:12])
            events_path = root / "events"
            events = events_path.read_text().splitlines() if events_path.exists() else []
            old_start = f"start {OLD[:12]}"
            new_start = f"start {NEW[:12]}"
            old_direct = f"direct {OLD[:12]}"
            new_direct = f"direct {NEW[:12]}"
            bridge_down = f"bridge down RAINER_APP_VERSION={OLD[:12]}"
            self.assertTrue(config.exists())
            for folder in ("release-aaaaaaaa", "release-bbbbbbbb", "postimport-cccccccc"):
                self.assertEqual((backups / folder / "database.dump").read_text(), "full")
            if (root / "dump-command").exists():
                args = (root / "dump-command").read_text().split()
                self.assertEqual({arg for arg in args if arg.startswith("--exclude")}, {
                    "--exclude-table-data=public.health_archivemeasurement",
                    "--exclude-table-data=public.health_archivestream",
                    "--exclude-table-data=public.health_exerciseroute",
                    "--exclude-table-data=public.health_weightmeasurement",
                })
            self.assertTrue((backups / "postimport-cccccccc/database.dump").exists())
            self.assertTrue((backups / "release-bbbbbbbb/deploy-no-google-health.dump").exists())
            if recent_backups is None:
                self.assertEqual(len(list(backups.glob("release-*/deploy-no-google-health.dump"))), 2)
                self.assertEqual((config.parent / "deploy-no-google-health.dump").exists(), fail == "backup" or mode == "plan")
            else:
                reused = recent_backups == "fresh" and mode == "apply" and fail != "pending"
                self.assertEqual(
                    "Skipping new release backup and rotation" in (root / "release-log").read_text(),
                    reused,
                )
                backup_events = root / "backup-events"
                if reused or fail == "pending":
                    self.assertFalse(backup_events.exists())
                    self.assertEqual(len(list(backups.glob("release-*/deploy-no-google-health.dump"))), 3)
                else:
                    self.assertEqual(backup_events.read_text().splitlines()[:3], ["dump", "restore", "restore"])
            if fail in ("backup", "migration", "pending") or mode == "plan":
                self.assertEqual(events, [])
            elif fail == "bridge":
                self.assertEqual(events, ["bridge up"])
            elif fail == "direct":
                self.assertEqual(events, ["bridge up", new_start, new_direct, "resume", old_start, old_direct, bridge_down])
            elif fail == "asset":
                self.assertEqual(
                    events, ["bridge up", new_start, new_direct, bridge_down, "asset", "resume",
                             old_start, old_direct, bridge_down]
                )
            else:
                self.assertEqual(events, ["bridge up", new_start, new_direct, bridge_down] + ["asset"] * 8)

    def test_release(self):
        with (patch.object(release, "git", return_value=NEW),
              patch.object(release.sp, "run", side_effect=RuntimeError("test failed")),
              patch.object(release.sp, "Popen") as ssh):
            with self.assertRaisesRegex(RuntimeError, "test failed"):
                release.release(NEW, "apply", Path("."))
            ssh.assert_not_called()
        for fail, mode in [("", "plan"), ("", "apply"), ("", "migrate"),
                           ("backup", "apply"), ("migration", "migrate"), ("bridge", "apply"),
                           ("direct", "apply"), ("asset", "apply")]:
            with self.subTest(failure=fail, mode=mode):
                self.run_case(fail, mode)

    def test_release_backup_reuse(self):
        for backups in ("fresh", "missing", "empty", "partial", "symlink",
                        "symlink-directory", "stale", "future"):
            with self.subTest(backups=backups):
                self.run_case(recent_backups=backups)
        self.run_case(fail="pending", recent_backups="fresh")
        self.run_case(fail="asset", recent_backups="fresh")
        self.run_case(mode="migrate", recent_backups="fresh")


if __name__ == "__main__":
    unittest.main()
