"""Per-user installer. Only the native application watches the pasteboard."""
import argparse
import hashlib
import os
from pathlib import Path
import plistlib
import re
import stat
import subprocess
import sys
import tempfile
import time

NAME = "iCloudRemoteOpen"
LABEL = "io.github.icloud-remote-open.helper"
SOURCE = Path(__file__).with_name(NAME + ".swift")
INFO = plistlib.dumps(dict(
    CFBundleIdentifier=LABEL, CFBundleExecutable=NAME, CFBundleName=NAME,
    CFBundlePackageType="APPL", CFBundleVersion="1", CFBundleShortVersionString="1.0",
    LSUIElement=True, NSPrincipalClass="NSApplication",
))
DOMAIN = "gui/" + str(os.getuid())
SERVICE = DOMAIN + "/" + LABEL
EXEC = Path("Contents/MacOS") / NAME


def identity():
    result = subprocess.run(["/usr/bin/security", "find-identity", "-v", "-p", "codesigning"],
                            text=True, capture_output=True, timeout=30)
    for digest, name in re.findall(r'\d+\) ([0-9A-Fa-f]{40}) "([^"]+)"', result.stdout):
        if name.startswith(("Apple Development:", "Mac Developer:", "Developer ID Application:")):
            return digest
    return "-"


def verify(app):
    return subprocess.run(["/usr/bin/codesign", "--verify", "--strict", app],
                          capture_output=True).returncode == 0


def digest():
    return hashlib.sha256(SOURCE.read_bytes() + INFO).hexdigest().encode()


def build(stage, signer=None):
    app = stage / (NAME + ".app")
    binary = app / EXEC
    binary.parent.mkdir(parents=True)
    (app / "Contents/Info.plist").write_bytes(INFO)
    subprocess.run(["/usr/bin/swiftc", "-warnings-as-errors", "-module-cache-path",
                    stage / "modules", SOURCE, "-o", binary], check=True)
    subprocess.run(["/usr/bin/codesign", "--force", "--sign", signer or identity(),
                    "--identifier", LABEL, app], check=True)
    if not verify(app):
        raise RuntimeError("Signature verification failed.")
    return app


def control(*args, check=True):
    return subprocess.run(["/bin/launchctl", *args], capture_output=True,
                          text=True, check=check, timeout=25)


def loaded():
    return control("print", SERVICE, check=False).returncode == 0


def disabled():
    return bool(re.search(r'"' + re.escape(LABEL) + r'"\s*=>\s*disabled',
                          control("print-disabled", DOMAIN).stdout))


def stop():
    if loaded():
        control("bootout", SERVICE)
        for _ in range(50):
            if not loaded():
                return
            time.sleep(0.1)
        raise RuntimeError("Could not stop service.")


class Installer:
    def __init__(self, home):
        self.home = home
        self.app = home / "Applications" / (NAME + ".app")
        self.agent = home / "Library/LaunchAgents" / (LABEL + ".plist")
        self.data = home / "Library/Application Support" / NAME
        self.log = self.data / "events.log"
        self.key = self.data / "build.sha256"
        self.binary = self.app / EXEC
        self.info = self.app / "Contents/Info.plist"

    def plist(self):
        return plistlib.dumps(dict(
            Label=LABEL, ProgramArguments=[str(self.binary)], AssociatedBundleIdentifiers=[LABEL],
            RunAtLoad=True, KeepAlive=True, ThrottleInterval=15, LimitLoadToSessionType="Aqua",
            ProcessType="Background", StandardOutPath=str(self.log), StandardErrorPath="/dev/null",
            Umask=0o077,
        ))

    def preflight(self):
        for path in (self.agent, self.log, self.key, self.info, self.binary):
            cur = self.home
            for part in path.relative_to(cur).parts:
                cur /= part
                try:
                    info = cur.lstat()
                except FileNotFoundError:
                    break
                valid = (stat.S_ISDIR(info.st_mode) if cur != path else
                         stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
                if not valid or info.st_uid != os.getuid():
                    raise RuntimeError("Unsafe installation path, ownership or link.")
        if self.app.exists() and (not self.info.is_file() or
                                  plistlib.loads(self.info.read_bytes()).get("CFBundleIdentifier") != LABEL):
            raise RuntimeError("Refusing to replace an unrelated application.")
        if self.agent.exists():
            cfg = plistlib.loads(self.agent.read_bytes())
            if cfg.get("Label") != LABEL or cfg.get("ProgramArguments") != [str(self.binary)]:
                raise RuntimeError("Refusing to replace an unrelated agent.")
        elif loaded():
            raise RuntimeError("Unrecognized loaded service.")

    def reusable(self, key):
        return (self.binary.is_file() and self.key.is_file() and self.key.read_bytes() == key
                and self.info.read_bytes() == INFO and verify(self.app))

    def probe(self, sample, smoke=False):
        print("Allow iCloud Drive access if prompted. Full Disk Access is unnecessary.", flush=True)
        cmd = [self.binary, "--smoke" if smoke else "--probe-icloud"]
        if sample is not None:
            cmd.append(sample)
        subprocess.run(cmd, check=True)

    def wait_ready(self, offset):
        for _ in range(160):
            status = control("print", SERVICE, check=False).stdout
            pid = re.search(r"^\s*pid = (\d+)\s*$", status, re.M)
            with self.log.open("rb") as log:
                log.seek(offset)
                lines = log.read().decode("utf-8", "replace").splitlines()
            if pid and any(line.endswith(" " + pid[1] + " ready") for line in lines):
                return
            if any(line.endswith(" clipboard-denied") for line in lines):
                raise RuntimeError("Check pasteboard access in System Settings.")
            time.sleep(0.25)
        raise RuntimeError("Helper did not become ready. Check pasteboard access and events.log.")

    def install(self, sample=None):
        for folder in (self.app.parent, self.agent.parent, self.data):
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        key = digest()
        with tempfile.TemporaryDirectory(dir=self.data) as tmp:
            stage = Path(tmp)
            changes = {}
            if self.reusable(key):
                print("Reusing verified application.")
            else:
                changes[self.app] = build(stage)
                changes[self.key] = stage / self.key.name
                changes[self.key].write_bytes(key)
            binary = changes.get(self.app, self.app) / EXEC
            subprocess.run([binary, "--self-test"], check=True, stdout=subprocess.PIPE)
            if digest() != key:
                raise RuntimeError("Source changed during build.")
            changes[self.agent] = stage / self.agent.name
            changes[self.agent].write_bytes(self.plist())
            if not self.log.exists():
                changes[self.log] = stage / self.log.name
                changes[self.log].touch(mode=0o600)
            self.apply(changes, key, sample)
        print("Helper ready. Allow pasteboard access when prompted.")

    def apply(self, changes, key=None, sample=None):
        # Keep displaced files outside the staging directory, including on rollback failure.
        active, off = loaded(), disabled()
        backup = Path(tempfile.mkdtemp(prefix="backup-", dir=self.data)) if changes else None
        saved, placed = [], []
        try:
            stop()
            for path, new in changes.items():
                if path.exists():
                    path.rename(backup / path.name)
                    saved.append(path)
                if new is not None:
                    new.rename(path)
                    placed.append(path)
            if key is None:
                control("disable", SERVICE)
                if saved:
                    print("Disabled. Original files retained in", backup)
                else:
                    print("Disabled.")
                return
            if self.agent.read_bytes() != self.plist() or not self.reusable(key):
                raise RuntimeError("Installed files failed verification.")
            self.probe(sample)
            offset = self.log.stat().st_size
            control("enable", SERVICE)
            control("bootstrap", DOMAIN, str(self.agent))
            self.wait_ready(offset)
        except BaseException:
            print("Restoring previous installation.", file=sys.stderr)
            if backup:
                print("Recovery directory:", backup, file=sys.stderr)
            if not placed and not saved and loaded() == active and disabled() == off:
                raise
            stop()
            for path in reversed(placed):
                path.rename(backup / ("failed-" + path.name))
            for path in reversed(saved):
                (backup / path.name).rename(path)
            if active or not off:
                control("enable", SERVICE)
            if active:
                control("bootstrap", DOMAIN, str(self.agent))
            if off:
                control("disable", SERVICE)
            raise

    def uninstall(self):
        self.data.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.apply(dict.fromkeys((self.agent, self.app, self.key, self.log)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("install", "smoke", "status", "disable", "uninstall"):
        sub = commands.add_parser(name)
        if name in ("install", "smoke"):
            sub.add_argument("--sample", help="existing file relative to iCloud Drive")
    args = parser.parse_args()
    if sys.platform != "darwin" or os.getuid() == 0 or os.stat("/dev/console").st_uid != os.getuid():
        parser.error("Run as the logged-in graphical user on macOS, without sudo.")
    os.umask(0o077)
    control("print", DOMAIN)
    inst = Installer(Path.home())
    inst.preflight()
    if args.action == "install":
        inst.install(args.sample)
    elif args.action == "smoke":
        if not verify(inst.app):
            raise RuntimeError("Install the signed helper first.")
        inst.probe(args.sample, smoke=True)
    elif args.action == "status":
        print("installed:", inst.app.exists(), "loaded:", loaded(), "disabled:", disabled(),
              "verified and current:", inst.reusable(digest()))
    elif args.action == "disable":
        inst.apply({})
    else:
        inst.uninstall()


if __name__ == "__main__":
    try:
        main()
    except subprocess.SubprocessError as exc:
        sys.exit("Command failed: " + Path(exc.cmd[0]).name + ". Check permissions and try again.")
    except (RuntimeError, OSError, ValueError, plistlib.InvalidFileException) as exc:
        sys.exit(str(exc))
