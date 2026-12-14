"""Offline release rehearsal. No SSH, Docker, real CA or database."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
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
        "compose up"*) echo "$RAINER_APP_VERSION" | tee version >> transitions ;;
        *pg_dump*) echo dump ;;
        *pg_restore*) cat >/dev/null; test "$FAIL" != backup ;;
        *sha256sum*) echo "$apk" ;;
        *migrate*) echo "$*" >> migrations; [[ $FAIL != migration || $* != *--noinput* ]] ;;
    esac
}
curl() {
    case "$*" in
        *anmeldung*) echo 'data-webauthn="login"' > "$ctx/login-response" ;;
        */static/*) test "$FAIL" != asset || return 1; echo asset ;;
        */daten/*) echo 401 ;;
        *) echo 302 ;;
    esac
}
"""


class Rehearsal(unittest.TestCase):
    def run_case(self, fail="", mode="apply"):
        import shlex
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "backups").mkdir()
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
                                     "timeline/detail-map.js", "lunch/lunch.css"):
                            (root / "asset").write_text("asset\n")
                            tar.add(root / "asset", "static/" + name)
                return NEW

            def local(cmd, **kw):
                remote = shlex.split(cmd[-1])
                command = remote[remote.index("bash"):]
                target = "cd /srv/homeserver-core/system/compose/rainerapp"
                self.assertIn(target, command[2])
                command[2] = STUBS + command[2].replace(target, "cd .")
                return REAL_POPEN(command, cwd=root, env=dict(os.environ, OLD=OLD, FAIL=fail), **kw)

            with patch.object(release, "git", fake_git), patch.object(release.sp, "Popen", local):
                if fail:
                    with self.assertRaises(RuntimeError):
                        release.release(NEW, mode, root)
                else:
                    release.release(NEW, mode, root)
            expected = OLD if fail or mode == "plan" else NEW
            self.assertEqual((root / "version").read_text().strip(), expected[:12])
            self.assertEqual((root / ".env").read_text().strip(), "RAINER_APP_VERSION=" + expected[:12])
            if fail in ("backup", "migration") or mode == "plan":
                self.assertFalse((root / "transitions").exists())
            if fail == "asset":
                self.assertEqual((root / "transitions").read_text().splitlines(), [NEW[:12], OLD[:12]])

    def test_release(self):
        for fail, mode in [("", "plan"), ("", "apply"), ("", "migrate"),
                           ("backup", "apply"), ("migration", "migrate"), ("asset", "apply")]:
            with self.subTest(failure=fail, mode=mode):
                self.run_case(fail, mode)


if __name__ == "__main__":
    unittest.main()
