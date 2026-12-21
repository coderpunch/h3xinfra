"""Exercise h3x-kata-install in a temporary root with a tiny local archive.

Use real GNU tar, checksum, lock and rename operations. Replace curl, df
and zstd with local stubs. No network access or root privileges required.
"""

import fcntl
import hashlib
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import unittest


FILES = Path(__file__).resolve().parents[1] / "files"
SCRIPT = FILES / "h3x-kata-install"
CONFIG = "share/defaults/kata-containers/runtime-rs"
DROPIN = f"{CONFIG}/config.d/50-h3xinfra-kata-ci.toml"
PAYLOAD = ("runtime-rs/bin/containerd-shim-kata-v2", "bin/qemu-system-x86_64", "libexec/virtiofsd",
           f"{CONFIG}/configuration-qemu-runtime-rs.toml", "share/kata-containers/vmlinux.container",
           "share/kata-containers/kata-containers.img")
VERSION = "4.4.0"
MIN_FREE = 10 * 1024 ** 3


class InstallerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.active = self.root / "kata"
        self.releases = self.root / "kata-releases"
        self.releases.mkdir()
        self.current = self.releases / VERSION
        self.hardening = self.root / "hardening.toml"
        shutil.copyfile(FILES / "kata-ci-hardening.toml", self.hardening)
        # No environment variable in the installed script can redirect root writes.
        self.script = SCRIPT.read_text()
        for old, new in (("releases=/opt/kata-releases", 'releases="$PWD/kata-releases"'),
                         ("active=/opt/kata", 'active="$PWD/kata"'),
                         ("hardening=/etc/h3xinfra/kata-ci-hardening.toml", 'hardening="$PWD/hardening.toml"'),
                         ("PATH=/usr/sbin:/usr/bin:/sbin:/bin", 'PATH="$PWD:/usr/bin:/bin"'),
                         ("$EUID == 0", "$EUID == " + str(os.geteuid()))):
            self.assertIn(old, self.script)
            self.script = self.script.replace(old, new)
        self.stub("df", 'printf "Avail\\n%s\\n" "$FREE"')
        self.stub("curl", """
            echo "$@" >> calls
            while [ "$1" != --output ]; do shift; done
            cp archive "$2"
        """)
        self.stub("zstd", "cat")  # The tiny test archive is uncompressed.
        self.payload = self.root / "payload"
        for name in PAYLOAD:
            path = self.payload / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("test")
            path.chmod(0o755)
        self.digest = self.archive()

    def stub(self, name, body):
        tool = self.root / name
        tool.write_text("#!/bin/sh\nset -eu\n" + body + "\n")
        tool.chmod(0o755)

    def archive(self):
        path = self.root / "archive"
        with tarfile.open(path, "w") as tar:
            tar.add(self.payload, arcname="./opt/kata")
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def run_script(self, *args, ok=False, free=MIN_FREE):
        result = subprocess.run(["bash", "-s", "--", *args], cwd=self.root, env={"FREE": str(free)},
                                input=self.script, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        self.assertFalse(list(self.releases.glob(".install.*")))
        return result.stderr

    def test_invalid_arguments_stop_before_download(self):
        for args in ((), (VERSION,), (VERSION, self.digest, "extra"), ("v4.4.0", self.digest),
                     ("4.4", self.digest), ("4.4.0/../x", self.digest), ("4.4.0; false", self.digest),
                     ("4.4.0\n", self.digest), (VERSION, self.digest.upper()), (VERSION, self.digest[:-1]),
                     (VERSION, self.digest + "\n"), (VERSION, "sha256:" + self.digest)):
            with self.subTest(args=args):
                self.assertIn("usage:", self.run_script(*args))
        self.assertFalse((self.root / "calls").exists())
        self.assertFalse(self.active.is_symlink())

    def test_install_repeat_change_and_rollback(self):
        self.run_script(VERSION, self.digest, ok=True)
        self.assertEqual(self.active.readlink(), self.current)
        self.assertEqual((self.current / DROPIN).read_bytes(), self.hardening.read_bytes())
        self.assertEqual((self.current / DROPIN).stat().st_mode & 0o777, 0o644)
        command = shlex.split((self.root / "calls").read_text())
        self.assertEqual(command[-1], "https://github.com/kata-containers/kata-containers/releases/download/"
                                      "4.4.0/kata-static-4.4.0-amd64.tar.zst")
        link = self.active.lstat().st_ino
        config = (self.current / DROPIN).stat().st_ino
        self.run_script(VERSION, self.digest, ok=True, free=0)
        self.assertEqual(link, self.active.lstat().st_ino)
        self.run_script("4.4.1", self.digest, ok=True)
        self.assertEqual(self.active.readlink(), self.releases / "4.4.1")
        self.run_script(VERSION, self.digest, ok=True, free=0)
        self.assertEqual(self.active.readlink(), self.current)
        self.assertEqual(config, (self.current / DROPIN).stat().st_ino)
        self.assertTrue((self.releases / "4.4.1").is_dir())
        self.assertEqual(len((self.root / "calls").read_text().splitlines()), 2)

    def test_disk_and_lock_stop_before_download(self):
        self.assertIn("10 GiB", self.run_script(VERSION, self.digest, free=MIN_FREE - 1))
        fd = os.open(self.releases, os.O_RDONLY)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.assertIn("another install", self.run_script(VERSION, self.digest))
        self.assertFalse((self.root / "calls").exists())

    def test_bad_archive_or_layout_preserves_active_release(self):
        self.run_script(VERSION, self.digest, ok=True)
        self.assertIn("SHA-256", self.run_script("4.4.1", "0" * 64))
        self.assertFalse((self.releases / "4.4.1").exists())
        for name in PAYLOAD:
            with self.subTest(missing=name):
                path = self.payload / name
                path.unlink()
                self.assertIn("missing", self.run_script("4.4.1", self.archive()))
                self.assertFalse((self.releases / "4.4.1").exists())
                self.assertEqual(self.active.readlink(), self.current)
                path.write_text("test")
                path.chmod(0o755)
        (self.payload / CONFIG / "config.d").mkdir()
        self.run_script("4.4.1", self.archive())
        self.assertFalse((self.releases / "4.4.1").exists())
        self.assertEqual(self.active.readlink(), self.current)

    def test_unsafe_cache_never_becomes_active(self):
        self.run_script("4.4.1", self.digest, ok=True)
        self.current.symlink_to(self.payload)
        self.run_script(VERSION, self.digest)
        self.current.unlink()
        shutil.copytree(self.payload, self.current)
        self.run_script(VERSION, self.digest)
        (self.current / DROPIN).parent.mkdir()
        (self.current / DROPIN).write_text("unexpected")
        self.run_script(VERSION, self.digest)
        shutil.copyfile(self.hardening, self.current / DROPIN)
        extra = self.current / CONFIG / "config.d" / "99-override.toml"
        extra.write_text("unexpected")
        self.run_script(VERSION, self.digest)
        extra.unlink()
        shim = self.current / PAYLOAD[0]
        shim.chmod(0o644)
        self.assertIn("cannot execute", self.run_script(VERSION, self.digest))
        shim.chmod(0o755)
        image = self.current / PAYLOAD[-1]
        image.unlink()
        image.symlink_to(self.payload / PAYLOAD[-1])
        self.run_script(VERSION, self.digest)
        self.assertEqual(self.active.readlink(), self.releases / "4.4.1")
        self.assertEqual(len((self.root / "calls").read_text().splitlines()), 1)
        image.unlink()
        image.symlink_to("image")
        image.with_name("image").write_text("test")
        self.run_script(VERSION, self.digest, ok=True, free=0)
        self.assertEqual(self.active.readlink(), self.current)

    def test_unexpected_destination_is_preserved(self):
        self.active.write_text("other")
        self.run_script(VERSION, self.digest)
        self.assertEqual(self.active.read_text(), "other")
        self.assertFalse((self.root / "calls").exists())


if __name__ == "__main__":
    unittest.main()
