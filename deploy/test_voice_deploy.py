"""Offline lifecycle tests for deploy/voice-service/deploy.sh."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


REVISION = "a" * 40
OLD_REVISION = "b" * 40


class VoiceDeployTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("bash") or not shutil.which("openssl"):
            raise unittest.SkipTest("bash and openssl are required for isolated shell tests")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="voice-deploy-test-")
        self.root = Path(self.temp.name)
        self.home = self.root / "home"
        self.work = self.root / "work"
        self.bin = self.root / "bin"
        for path in (self.home, self.work / "deploy/voice-service", self.work / "tasks", self.bin):
            path.mkdir(parents=True, exist_ok=True)
        self.log = self.root / "docker.log"
        self.state = self.root / "state"
        self.state.write_text("old_name=service\nnew=0\n", encoding="utf-8")
        self.voice_home = self.home / "rainer-voice-pilot"
        self.voice_home.mkdir()
        (self.voice_home / "voice.key").write_text("", encoding="utf-8")
        os.chmod(self.voice_home / "voice.key", 0o600)

        key = self.root / "key.pem"
        cert = self.work / "tasks/voice.pem"
        subprocess.run([
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
            "-subj", "/CN=voice-test", "-addext", "subjectAltName=IP:172.19.2.4",
            "-keyout", str(key), "-out", str(cert),
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        (self.voice_home / "voice.key").write_bytes(key.read_bytes())
        os.chmod(self.voice_home / "voice.key", 0o600)

        (self.voice_home / "model.bin").write_text("model fixture\n", encoding="utf-8")
        checksum = subprocess.check_output(["sha256sum", "model.bin"], cwd=self.voice_home, text=True)
        (self.work / "deploy/voice-service/models.sha256").write_text(checksum, encoding="utf-8")
        (self.work / "deploy/voice-service/compose.yaml").write_text("services: {voice: {image: fixture}}\n", encoding="utf-8")
        source = Path(__file__).with_name("voice-service") / "deploy.sh"
        script = source.read_text(encoding="utf-8")
        script = script.replace("export PATH=/usr/bin:/bin", f'export PATH="{self.bin}:/usr/bin:/bin"')
        (self.work / "deploy/voice-service/deploy.sh").write_text(script, encoding="utf-8")
        self._write_shim("hostname", "#!/bin/sh\necho rg-ws\n")
        self._write_shim("id", "#!/bin/sh\ncase $1 in -un) echo rger ;; -u|-g) echo 1000 ;; *) exit 2 ;; esac\n")
        self._write_shim("docker", self._docker_stub())
        self._write_shim("timeout", "#!/bin/sh\nshift\nexec \"$@\"\n")

    def tearDown(self):
        self.temp.cleanup()

    def _write_shim(self, name, content):
        path = self.bin / name
        path.write_text(content, encoding="utf-8")
        path.chmod(0o755)

    def _docker_stub(self):
        return f'''#!/bin/sh
echo "$*" >> '{self.log}'
state='{self.state}'
fail="${{FAIL_CASE:-}}"
old_name=$(sed -n 's/^old_name=//p' "$state")
new=$(sed -n 's/^new=//p' "$state")
if [ "$1" = compose ]; then
  shift
  case " $* " in
    *" config -q "*) exit 0 ;;
    *" build voice "*) exit 0 ;;
    *" run --rm "*) [ "$fail" != smoke ] || exit 41; exit 0 ;;
    *" up -d "*) [ "$fail" != up ] || exit 42; sed -i 's/^new=.*/new=1/' "$state"; exit 0 ;;
  esac
fi
case "$1" in
  ps)
    case " $* " in
      *" label=net.gerhards.voice.revision="*) [ "$new" = 1 ] && echo newid ;;
      *) [ "$old_name" = service ] && echo oldid ;;
    esac ;;
  inspect)
    case "$3" in
      *'.State.Running'*) echo true ;;
      *'.Config.Labels'*) echo '{OLD_REVISION}' ;;
      *'.Name}}'*) echo "/$old_name" ;;
      *) echo "oldid running fixture healthy" ;;
    esac ;;
  port) echo 172.19.2.4:18473 ;;
  stop|start|rename) [ "$1" != rename ] || {{ [ "$2" != oldid ] || sed -i "s/^old_name=.*/old_name=$3/" "$state"; }} ;;
  exec) [ "$2" = oldid ] || [ "$fail" != health ] || [ "$new" != 1 ] || exit 43 ;;
esac
exit 0
'''.replace("{OLD_REVISION}", OLD_REVISION)

    def run_deploy(self, mode, fail=""):
        env = os.environ.copy()
        env.update(HOME=str(self.home), FAIL_CASE=fail)
        return subprocess.run(
            ["bash", "deploy/voice-service/deploy.sh", REVISION, mode],
            cwd=self.work, env=env, text=True, capture_output=True,
        )

    def docker_log(self):
        return self.log.read_text(encoding="utf-8").splitlines()

    def test_check_does_not_stop_existing_service(self):
        result = self.run_deploy("check")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any(line.startswith("stop ") for line in self.docker_log()))

    def test_failed_smoke_restores_previous_service(self):
        result = self.run_deploy("apply", "smoke")
        log = self.docker_log()
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(any(line.startswith("stop -t 45 oldid") for line in log))
        self.assertTrue(any(line.startswith("start oldid") for line in log))
        self.assertFalse(any(" up -d " in line for line in log))

    def test_health_failure_after_new_service_up_rolls_back(self):
        result = self.run_deploy("apply", "health")
        log = self.docker_log()
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(any(" up -d " in line for line in log))
        self.assertTrue(any(line.startswith("stop -t 45 newid") for line in log))
        self.assertTrue(any(line.startswith("start oldid") for line in log))

    def test_success_keeps_new_service_and_does_not_restart_previous(self):
        result = self.run_deploy("apply")
        log = self.docker_log()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(any(" up -d " in line for line in log))
        self.assertFalse(any(line.startswith("start oldid") for line in log))
        self.assertFalse(any(line.startswith("stop -t 45 newid") for line in log))


if __name__ == "__main__":
    unittest.main()
