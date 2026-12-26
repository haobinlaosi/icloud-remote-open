"""Offline macOS integration tests. No real agent, certificate store or shared clipboard."""
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "helper"))
import install as i

BUILD = ROOT / ".build"


def setUpModule():
    global work, bundle, binary, env
    BUILD.mkdir(exist_ok=True)
    temp = tempfile.TemporaryDirectory(dir=BUILD)
    unittest.addModuleCleanup(temp.cleanup)
    work = Path(temp.name)
    env = dict(os.environ, TMPDIR=str(work), CFFIXED_USER_HOME=str(work))
    bundle = i.build(work, signer="-")
    binary = bundle / i.EXEC


class Native(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir=work))
        self.home = Path(tempfile.mkdtemp(dir=work))

    def validate(self, rel, expected=None, root=None):
        p = subprocess.run([binary, "--validate", rel, "--root", root or self.root],
                           env=dict(env, CFFIXED_USER_HOME=str(self.home)),
                           capture_output=True, text=True)
        if expected:
            self.assertEqual((p.returncode, p.stdout.strip()), (0, expected), rel)
        else:
            self.assertEqual(p.returncode, 1, rel)
            if len(rel) > 10:
                self.assertNotIn(rel, p.stdout + p.stderr)

    def test_strict_signature_and_self_test(self):
        self.assertTrue(i.verify(bundle))
        result = subprocess.check_output([binary, "--self-test"], env=env, text=True)
        for tag in ("core-tests-ok", "reveal-tests-ok", "self-test-ok"):
            self.assertIn(tag, result)

    def test_plain_folder_and_unicode(self):
        folder = self.root / "Reports 2026"
        folder.mkdir()
        (folder / "résumé 报告.PDF").touch()
        self.validate(folder.name, "dir")
        self.validate("Reports 2026/re\u0301sume\u0301 报告.PDF", "file")

    def test_exact_extensions(self):
        for ext in ("pdf md markdown txt csv tsv rtf rtfd doc docx xls xlsx ppt pptx pages "
                    "numbers key jpg jpeg png webp heic tif tiff gif bmp avif mp4 mov m4v webm "
                    "mkv avi aac mp3 m4a flac wav html htm json ipynb epub").split():
            name = "report." + ext
            (self.root / name).touch()
            self.validate(name, "file")
        for name in ["report", "doc.pdfx", "app.sh", "file.py", "x.url", "a.pdf.command",
                     "app.js", "a.webloc", "a.svg", "a.pdf ", "a.zip", "doc.pｄf", ".hidden.pdf"]:
            (self.root / name).touch()
            self.validate(name)

    def test_invalid_components(self):
        (self.root / "public.txt").touch()
        for path in ["", "/public.txt", "./public.txt", "../public.txt", "public.txt/",
                     "a\\b", "a:b", "a//b", "a\u202eb", "a\nb", "a..b", "a／b", "a" * 4097]:
            self.validate(path)
        for name in ["node_modules", "__pycache__", "_to_delete", ".hidden", "  .hidden",
                     "x.workflow", "run.APP", "t.command", "x.pkg", "test.rtfd", "book.pages",
                     "sheet.numbers", "deck.key", "run.ａｐｐ"]:
            folder = self.root / name
            folder.mkdir()
            (folder / "public.txt").touch()
            self.validate(name)
            self.validate(name + "/public.txt")

    def test_special_files_links_and_root(self):
        os.mkfifo(self.root / "pipe.txt")
        self.validate("pipe.txt")
        (self.root / "dir").mkdir()
        (self.root / "dir/f.txt").touch()
        for name, target in [("pass.txt", self.root / "dir/f.txt"), ("dirlink", self.root / "dir"),
                             ("outside", work), ("broken.txt", self.root / "none")]:
            (self.root / name).symlink_to(target)
            self.validate(name)
        self.validate("dirlink/f.txt")
        self.validate("f.txt", root=self.root / "dirlink")

    def test_executable_hidden(self):
        item = self.root / "x.txt"
        item.touch()
        for flag in [1, 8, 64]:
            item.chmod(0o600 | flag)
            self.validate(item.name)
        item.chmod(0o600)
        os.chflags(item, stat.UF_HIDDEN)
        self.validate(item.name)

    def test_finder_alias_flag(self):
        alias = self.root / "alias.txt"
        alias.touch()
        subprocess.run(["/usr/bin/xattr", "-wx", "com.apple.FinderInfo",
                        "00" * 8 + "80" + "00" * 23, alias], check=True)
        self.validate(alias.name)

    def test_config_fails_closed(self):
        cfg = self.home / ".config/icloud-remote-open/config.json"
        cfg.parent.mkdir(parents=True)
        (self.root / "Drafts").mkdir()
        (self.root / "ok.txt").touch()
        cfg.write_text(json.dumps({"excludedDirs": ["ＤＲＡＦＴＳ"], "openPrefixes": ["OPEN_V2:"]}))
        self.validate("Drafts")
        self.validate("ok.txt", "file")
        for bad in ["{", '{"excludedDirs": "x"}', '{"openPrefixes":[""]}', '{"typo":true}',
                    '{"openPrefixes":["ICLOUD_REVEAL_V1:"]}']:
            cfg.write_text(bad)
            self.validate("ok.txt")


class Install(unittest.TestCase):
    def setUp(self):
        self.inst = i.Installer(Path(tempfile.mkdtemp(dir=work)))
        self.active, self.off = False, True
        self.fail = False

        def launch(cmd, *args, **kwargs):
            if cmd == "print":
                return subprocess.CompletedProcess([], int(not self.active), "pid = 77")
            if cmd == "print-disabled":
                line = '"%s" => disabled' % i.LABEL if self.off else ""
                return subprocess.CompletedProcess([], 0, line)
            if cmd == "bootstrap":
                if self.fail:
                    self.fail = False
                    raise RuntimeError("bootstrap failed")
                self.active = True
                with self.inst.log.open("a") as f:
                    f.write("date 77 ready\n")
            elif cmd == "bootout":
                self.active = False
            elif cmd in ("enable", "disable"):
                self.off = cmd == "disable"
            else:
                self.failTest(cmd)

        def stage(path):
            return Path(shutil.copytree(bundle, path / bundle.name))

        for obj, attr, kwargs in [(i, "control", dict(side_effect=launch)),
                                  (i, "build", dict(side_effect=stage)), (self.inst, "probe", {})]:
            mock = patch.object(obj, attr, **kwargs)
            mock.start()
            self.addCleanup(mock.stop)
        env_patch = patch.dict(os.environ, TMPDIR=str(work), CFFIXED_USER_HOME=str(work))
        env_patch.start()
        self.addCleanup(env_patch.stop)

    def test_plist(self):
        cfg = plistlib.loads(self.inst.plist())
        self.assertEqual(cfg["ProgramArguments"], [str(self.inst.binary)])
        self.assertEqual(cfg["Label"], "io.github.icloud-remote-open.helper")
        self.assertTrue(cfg["KeepAlive"] and cfg["RunAtLoad"])
        self.assertTrue(plistlib.loads(i.INFO)["LSUIElement"])

    def test_signer_selection(self):
        value = "A" * 40
        with patch.object(subprocess, "run") as run:
            run.return_value.stdout = '1) ' + value + ' "Apple Development: Example"'
            self.assertEqual(i.identity(), value)
            run.return_value.stdout = ""
            self.assertEqual(i.identity(), "-")

    def test_reuse_and_uninstall(self):
        ins = self.inst
        ins.preflight()
        ins.install("sample.pdf")
        ins.probe.assert_called_with("sample.pdf")
        inode = ins.binary.stat().st_ino
        ins.preflight()
        ins.install()
        self.assertEqual(i.build.call_count, 1)
        self.assertEqual(ins.binary.stat().st_ino, inode)
        self.assertTrue(ins.reusable(i.digest()))
        ins.apply({})
        self.assertTrue(self.off and not self.active and ins.app.exists())
        ins.uninstall()
        self.assertFalse(any(p.exists() for p in (ins.app, ins.agent, ins.log, ins.key)))
        self.assertTrue(any(i.verify(p) for p in ins.data.glob("backup-*/*.app")))

    def test_first_install_probe_failure(self):
        ins = self.inst
        ins.probe.side_effect = RuntimeError("probe failed")
        with self.assertRaisesRegex(RuntimeError, "probe failed"):
            ins.install()
        self.assertTrue(self.off and not self.active)
        self.assertFalse(any(p.exists() for p in (ins.app, ins.agent, ins.log, ins.key)))

    def test_damaged_signature_not_reused(self):
        ins = self.inst
        ins.install()
        with ins.binary.open("ab") as f:
            f.write(b"modified")
        self.assertFalse(ins.reusable(i.digest()))
        ins.install()
        self.assertEqual(i.build.call_count, 2)
        self.assertTrue(ins.reusable(i.digest()))

    def test_partial_upgrade_failure(self):
        ins = self.inst
        ins.install()
        ins.key.write_bytes(b"previous")
        inode = ins.binary.stat().st_ino
        rename = Path.rename

        def partial(path, dest):
            if dest == ins.agent and not path.parent.name.startswith("backup-"):
                raise OSError("simulated write failure")
            return rename(path, dest)

        with patch.object(Path, "rename", partial):
            with self.assertRaisesRegex(OSError, "simulated write failure"):
                ins.install()
        self.assertEqual(ins.binary.stat().st_ino, inode)
        self.assertEqual(ins.key.read_bytes(), b"previous")
        self.assertEqual(ins.agent.read_bytes(), ins.plist())
        self.assertTrue(self.active and not self.off)

    def test_upgrade_rollback(self):
        ins = self.inst
        ins.install()
        ins.key.write_bytes(b"old")
        inode = ins.binary.stat().st_ino
        self.fail = True
        with self.assertRaisesRegex(RuntimeError, "bootstrap failed"):
            ins.install()
        self.assertEqual(inode, ins.binary.stat().st_ino)
        self.assertEqual(ins.key.read_bytes(), b"old")
        self.assertEqual(ins.agent.read_bytes(), ins.plist())
        self.assertTrue(self.active and not self.off)

    def test_foreign_installation_protected(self):
        ins = self.inst
        ins.app.parent.mkdir()
        ins.app.symlink_to(bundle)
        with self.assertRaises(RuntimeError):
            ins.preflight()


class Distribution(unittest.TestCase):
    def test_public_tree(self):
        # Additional release terms can be supplied privately, one per line.
        terms = os.getenv("RELEASE_DENYLIST", "").casefold().splitlines()
        pattern = re.compile(r"/User[s]/[^/\s]+|MacB[o]ok\s+(Air|Pro)|system[_]profiler|"
                             r"Library/Keychain[s]|[\w.+-]+@[\w.-]+\.[a-z]{2,}", re.I)
        for folder, dirs, files in os.walk(ROOT, followlinks=False):
            dirs[:] = [d for d in dirs if d not in {".git", ".build", "__pycache__"}]
            for name in dirs + files:
                path = Path(folder) / name
                self.assertFalse(path.is_symlink())
                text = str(path.relative_to(ROOT))
                if path.is_file() and not name.endswith(".pyc"):
                    text += "\n" + path.read_text(encoding="utf-8")
                self.assertIsNone(pattern.search(text), name)
                self.assertFalse(any(t and t in text.casefold() for t in terms), name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
