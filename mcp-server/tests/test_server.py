"""Exercise both the Python entry point and its packaged HTML without opening any files."""
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True
import server as s


class CardMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = {}

    def handle_starttag(self, tag, attrs):
        self.tags[tag] = dict(attrs)


class Server(unittest.TestCase):
    def setUp(self):
        build = HERE.parent / ".build"
        build.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=build)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "Reports"
        self.folder.mkdir()
        self.file = self.folder / "Q1 计划.pdf"
        self.file.touch()
        self.rel = self.file.relative_to(self.root).as_posix()
        env = patch.dict(os.environ, ICLOUD_REMOTE_OPEN_ROOT=str(self.root),
                         ICLOUD_REMOTE_OPEN_EXCLUDED="Archive, Drafts")
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(s.HANDLES.clear)

    def test_paths_and_tokens(self):
        for raw in [self.rel, str(self.file)]:
            item = s.describe(raw)
            self.assertEqual(item["kind"], "file")
            self.assertEqual(item["openToken"], "ICLOUD_OPEN_V1:" + self.rel)
            self.assertEqual(item["revealToken"], "ICLOUD_REVEAL_V1:" + self.rel)
        folder = s.describe("Reports")
        self.assertEqual(folder["kind"], "folder")
        self.assertEqual(folder["openToken"], "ICLOUD_OPEN_V1:Reports")
        self.assertNotIn("revealToken", folder)

    def test_excluded_filtered_before_lookup(self):
        with patch.object(Path, "lstat", side_effect=AssertionError):
            for raw in ["Reports/ＡＲＣＨＩＶＥ/x.pdf", "drafts", "Reports/node_modules/x.txt",
                        "X/../x", "X//Y", "X\\Y", "foo:bar", "a\nb", "a\u202eb", ".hidden"]:
                with self.assertRaises(ValueError):
                    s.resolve(raw)
        (self.root / "archive").mkdir()
        result = s.show_open_card({"items": ["archive", {"path": self.rel}, "absent"]})
        self.assertEqual(len(result["structuredContent"]["items"]), 1)
        self.assertNotIn("archive", json.dumps(result))
        self.assertNotIn(str(self.root), json.dumps(result))

    def test_outside_links_packages_executables(self):
        (self.root / "link").symlink_to(self.folder)
        (self.root / "x.pdf").symlink_to(self.file)
        (self.root / "test.pages").mkdir()
        (self.root / "test.APP").mkdir()
        (self.root / "test.xyz").touch()
        self.file.chmod(0o701)
        for raw in [str(self.root) + "-other/file.txt", str(self.root.parent), self.rel,
                    "link", "x.pdf", "test.pages", "test.APP", "test.xyz", "Reports/absent.txt"]:
            self.assertTrue(s.show_open_card({"items": [raw]})["isError"], raw)

    def test_local_revalidation(self):
        item = s.describe(self.rel)
        with patch.object(subprocess, "run") as run:
            for mode in ("open", "reveal"):
                args = dict(mode=mode, handle=item["handle"])
                self.assertFalse(s.local_action(args)["isError"])
                self.assertEqual(run.call_args.args[0][-1], str(self.file))
            self.assertIn("-R", run.call_args.args[0])
            self.file.rename(self.folder / "old.pdf")
            self.file.touch()
            self.assertTrue(s.local_action(args)["isError"])
            self.assertTrue(s.local_action(dict(mode="open", path=self.rel))["isError"])
            self.assertEqual(run.call_count, 2)

    def test_bad_input(self):
        for items in ([], ["Reports"] * 33, [None], "Reports", [{}]):
            self.assertTrue(s.show_open_card({"items": items})["isError"])
        self.assertIsNone(s.handle_request(dict(method="notifications/initialized")))
        self.assertIn("error", s.handle_request(dict(method="resources/read", id=1)))

    def test_html_and_tool_contract(self):
        tools = s.handle_request(dict(id=1, method="tools/list"))["result"]["tools"]
        self.assertEqual(tools[0]["_meta"]["ui"]["resourceUri"], s.CARD)
        self.assertEqual(tools[1]["_meta"]["ui"]["visibility"], ["app"])
        resource = s.handle_request(dict(id=2, method="resources/read", params=dict(uri=s.CARD)))
        content = resource["result"]["contents"][0]
        self.assertEqual(content["mimeType"], "text/html;profile=mcp-app")
        html = content["text"]
        parser = CardMarkup()
        parser.feed(html)
        self.assertIn("readonly", parser.tags["input"])
        self.assertIn("main", parser.tags)
        self.assertNotIn("src", parser.tags["script"])
        self.assertNotIn("innerHTML", html)
        for text in ("Open Locally", "Reveal Locally", "Remote Open", "Remote Reveal",
                     "navigator.clipboard.writeText", "manual.select()", "⌘C",
                     "ui/initialize", "ui/notifications/tool-result", "tools/call"):
            self.assertIn(text, html)
        self.assertEqual(html.count('if (item.kind === "file") add('), 2)

    def test_stdio(self):
        requests = [dict(method="initialize", id=0), dict(method="notifications/initialized"),
                    dict(method="tools/call", id=1, params=dict(name="show_open_card",
                         arguments=dict(items=[self.rel, "Reports"])))]
        data = "bad\n" + "".join(json.dumps(r) + "\n" for r in requests)
        response = subprocess.check_output([sys.executable, "-B", s.__file__], text=True, input=data)
        error, hello, card = map(json.loads, response.splitlines())
        self.assertEqual(error["error"]["code"], -32700)
        self.assertEqual(hello["id"], 0)
        self.assertEqual(len(card["result"]["structuredContent"]["items"]), 2)
        self.assertIn("ICLOUD_REVEAL_V1:", card["result"]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
