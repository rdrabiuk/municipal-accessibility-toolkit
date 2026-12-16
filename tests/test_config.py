"""Offline configuration acceptance tests."""

import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest.mock import patch

import crawler_config as config

ROOT = Path(__file__).resolve().parents[1]


class ConfigTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.enterContext(patch.object(config, "PROJECT_ROOT", self.root))
        self.file = self.root / "test.json"
        self.data = {
            "schema_version": 1,
            "municipality": {"name": "Town B"},
            "allowed_hosts": ["town-b.example"],
            "start_urls": ["https://town-b.example/"],
            "crawl": {"max_pages": 5, "max_documents": 10},
            "output": {"directory": "output/town-b"},
        }

    def load(self):
        self.file.write_text(json.dumps(self.data), encoding="utf-8")
        return config.load_config(self.file)

    def invalid(self, field):
        with self.assertRaises(config.ConfigError) as error:
            self.load()
        self.assertIn(field, str(error.exception))

    def test_cfg01_minimal(self):
        c = self.load()
        self.assertEqual(c.municipality.state, "")
        self.assertEqual(c.documents.extensions, config.EXTENSIONS)
        self.assertEqual(c.documents.path_prefixes, ())
        self.assertIsNone(c.documents.media_id_prefix)
        self.assertEqual(c.exclude, config.ExclusionConfig((), ()))
        self.assertEqual(c.crawl.delay_seconds, 1.0)
        self.assertEqual(c.output.directory, self.root / "output/town-b")
        with self.assertRaises(FrozenInstanceError):
            c.crawl.max_pages = 30

    def test_cfg02_complete(self):
        c = config.load_config(ROOT / "configs/example.json")
        self.assertEqual(c.municipality.name, "Town of Alder Brook")
        self.assertEqual(len(c.start_urls), 2)
        self.assertEqual(c.allowed_hosts, {"town-a.example", "www.town-a.example"})
        self.assertEqual(c.documents.extensions, (".pdf", ".docx"))
        self.assertEqual(c.documents.path_prefixes, ("/media", "/documents/download"))
        self.assertEqual(c.documents.media_id_prefix, "/media")
        self.assertEqual(c.exclude.link_text[0], "View PDF")
        self.assertEqual(c.crawl, config.CrawlConfig(25, 100, 1.0))

    def test_cfg03_malformed(self):
        self.file.write_text("{")
        with self.assertRaisesRegex(config.ConfigError, "line 1"):
            config.load_config(self.file)

    def test_cfg04_name(self):
        self.data["municipality"] = {}
        self.invalid("municipality.name")
        self.data["municipality"]["name"] = " "
        self.invalid("municipality.name")

    def test_cfg05_empty_seeds(self):
        self.data["start_urls"] = []
        self.invalid("start_urls")

    def test_cfg06_unauthorized_seed(self):
        self.data["start_urls"].append("https://town-a.example/")
        self.invalid("start_urls[1]")

    def test_cfg07_version(self):
        for value in (2, True, 1.0, "1"):
            self.data["schema_version"] = value
            self.invalid("schema_version")

    def test_cfg08_unknown_fields(self):
        self.data["crawl"]["delay_second"] = 1
        self.invalid("crawl.delay_second")
        self.data["extra"] = {}
        self.invalid("extra")

    def test_cfg09_limits(self):
        for limit in ("max_pages", "max_documents"):
            for value in (0, -1, 0.5, None):
                self.data["crawl"][limit] = value
                self.invalid("crawl." + limit)
            self.data["crawl"][limit] = 5

    def test_cfg10_boolean(self):
        self.data["crawl"]["max_pages"] = True
        self.invalid("crawl.max_pages")

    def test_cfg11_delay(self):
        for value in (False, "1", 0.49, float("nan"), float("inf"), 10**400):
            self.data["crawl"]["delay_seconds"] = value
            self.invalid("crawl.delay_seconds")
        self.data["crawl"]["delay_seconds"] = 0.5
        self.assertEqual(self.load().crawl.delay_seconds, 0.5)

    def test_cfg12_output_escape(self):
        for value in ("output", "/tmp/run", "../run", "output/../run",
                      "output/./run", "output//run", "output/..\\run", "output/"):
            self.data["output"]["directory"] = value
            self.invalid("output.directory")

    def test_cfg13_duplicate_key(self):
        self.file.write_text('{"crawl":{"max_pages":2,"max_pages":3}}')
        with self.assertRaisesRegex(config.ConfigError, "duplicate JSON key 'max_pages'"):
            config.load_config(self.file)

    def test_cfg14_side_effects(self):
        with patch("socket.socket", side_effect=AssertionError("network")), \
                patch.object(Path, "mkdir", side_effect=AssertionError("directory creation")):
            self.load()
            self.data["output"]["directory"] = "../escape"
            self.invalid("output.directory")
        self.assertEqual(list(self.root.iterdir()), [self.file])

    def test_no_site_packages_and_other_working_directory(self):
        self.load()
        code = (
            "import sys; sys.path.insert(0, sys.argv[1]); import crawler_config as c; "
            "print(c.load_config('test.json').output.directory)"
        )
        result = subprocess.check_output(
            [sys.executable, "-ISB", "-c", code, str(ROOT)], cwd=self.root, text=True)
        self.assertEqual(result.strip(), str(ROOT / "output/town-b"))

    def test_symlink_escape(self):
        output = self.root / "output"
        output.mkdir()
        (output / "town-b").symlink_to(self.root / "outside")
        self.invalid("output.directory")

    def test_symlink_root(self):
        (self.root / "output").symlink_to(self.root / "outside")
        self.invalid("output.directory")

    def test_file_collision(self):
        (self.root / "output").write_text("existing")
        self.invalid("output.directory")

    def test_excluded_seed_boundaries(self):
        self.data["exclude"] = {"path_prefixes": ["/admin/"]}
        for path in ("/admin", "/admin/", "/admin/users?x=1"):
            self.data["start_urls"] = ["https://town-b.example" + path]
            self.invalid("start_urls[0]")
        self.data["start_urls"] = ["https://town-b.example/administrator"]
        self.assertEqual(self.load().exclude.path_prefixes, ("/admin",))

    def test_invalid_prefix(self):
        for value in ("/", "media", "/a/../b", "/media?x", "/a//b", "/a/*"):
            self.data["documents"] = {"path_prefixes": [value]}
            self.invalid("documents.path_prefixes[0]")

    def test_extensions(self):
        self.data["documents"] = {"extensions": []}
        self.assertEqual(self.load().documents.extensions, ())
        self.data["documents"]["extensions"] = [".PDF"]
        self.assertEqual(self.load().documents.extensions, (".pdf",))
        self.data["documents"]["extensions"] = [".exe"]
        self.invalid("documents.extensions[0]")

    def test_invalid_hosts(self):
        for value in ("*.example", "town-b.example:443", "localhost", "127.0.0.1",
                      "https://town-b.example", "a..example", "-a.example"):
            self.data["allowed_hosts"] = [value]
            self.invalid("allowed_hosts[0]")

    def test_seed_syntax(self):
        for value in ("http://town-b.example", "https://town-b.example:8080",
                      "https://user@town-b.example", "https://[", "/relative",
                      "https://town-b.example/a/../b", "https://town-b.example/%2f"):
            self.data["start_urls"] = [value]
            self.invalid("start_urls[0]")

    def test_missing_file(self):
        with self.assertRaisesRegex(config.ConfigError, "cannot read configuration"):
            config.load_config(self.file)

    def test_section_types(self):
        for key in ("crawl", "documents", "exclude", "output", "municipality"):
            original = self.data.get(key, {})
            self.data[key] = []
            self.invalid(key)
            self.data[key] = original
