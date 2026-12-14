"""WSL release driver. Only run from a reviewed checkout, never from an untrusted PR."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shlex
import subprocess as sp
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def git(*args):
    env = os.environ.copy()
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR"):
        env.pop(key, None)
    link = ROOT / ".git"
    if link.is_file():
        path = link.read_text().strip().removeprefix("gitdir: ")
        if re.match("[a-zA-Z]:", path):
            env["GIT_DIR"] = sp.check_output(["wslpath", "-u", path], text=True).strip()
            env["GIT_WORK_TREE"] = str(ROOT)
    return sp.check_output(["git", *args], cwd=ROOT, env=env, text=True).strip()


def check_main(rev):
    if git("ls-remote", "--exit-code", "origin", "refs/heads/main").split()[0] != rev:
        raise RuntimeError("origin/main changed. Review and test again.")


def package(rev, assets, archive):
    apk = assets / "rainer-lunch.apk"
    digest = hashlib.sha256(apk.read_bytes()).hexdigest()
    if digest != (assets / "apk.sha256").read_text().strip():
        raise ValueError("APK checksum mismatch")
    git("archive", "--format=tar", "--output=" + str(archive), rev)
    with tarfile.open(archive, "a", dereference=True) as tar:
        for name, source in [("ca.pem", assets / "ca.pem"), ("lunch/rainer-lunch.apk", apk)]:
            if not source.is_file() or name in tar.getnames():
                raise ValueError(name)
            tar.add(source, arcname=name, recursive=False)
    return digest


def release(rev, mode, assets):
    if not re.fullmatch("[0-9a-f]{40}", rev) or git("rev-parse", rev + "^{commit}") != rev:
        raise ValueError("Use full, locally fetched main commit")
    check_main(rev)
    if mode != "plan":
        sp.run(["bash", str(HERE / "testbench.sh"), rev], cwd=ROOT, check=True)
        check_main(rev)
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "build.tar"
        digest = package(rev, assets, archive)
        script = (HERE / "release-remote.sh").read_text()
        command = shlex.join(["sudo", "-n", "flock", "-x", "-w", "900",
                              "/run/lock/rainerapp-bars-deploy.lock", "bash", "-c",
                              script, "release", rev, mode, digest, str(archive.stat().st_size)])
        ssh = ["ssh", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
               "-oServerAliveInterval=20", "-oServerAliveCountMax=4",
               "rger@172.19.2.2", command]
        with sp.Popen(ssh, stdin=sp.PIPE, stdout=sp.PIPE) as proc:
            try:
                live = proc.stdout.readline().decode().strip()
                print("Live", live, "Target", rev, flush=True)
                if not re.fullmatch("[0-9a-f]{40}", live):
                    raise RuntimeError("Unknown live image")
                git("merge-base", "--is-ancestor", live, rev)
                check_main(rev)
                proc.stdin.write(b"verified\n")
                if mode != "plan" and live != rev:
                    import shutil
                    with archive.open("rb") as src:
                        shutil.copyfileobj(src, proc.stdin)
                    proc.stdin.flush()
                    if proc.stdout.readline() != b"ready\n":
                        raise RuntimeError("Build or backup failed")
                    check_main(rev)
                    proc.stdin.write(b"activate\n")
                proc.stdin.close()
                if proc.wait():
                    raise RuntimeError("Release failed, check remote status")
            finally:
                proc.stdin.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision")
    parser.add_argument("--assets", type=Path, default=Path.home()/".local/share/rainer-release")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--additive-migrations", action="store_true")
    args = parser.parse_args()
    if args.additive_migrations and not args.apply:
        parser.error("--additive-migrations requires --apply")
    release(args.revision, "migrate" if args.additive_migrations else
            "apply" if args.apply else "plan", args.assets)
