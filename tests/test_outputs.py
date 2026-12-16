"""Compare the serializer with independently specified, literal golden files."""

import csv
import json
import os
import subprocess
import sys
import unittest
from dataclasses import replace
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from crawler_config import load_config
from crawler_output import DOCUMENT_FIELDS, LINK_FIELDS, PAGE_FIELDS, serialize_inventory
from municipal_crawler import OfflineCrawler, OfflineResponse

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "tests/fixtures/golden"
A = "https://town-a.example"
STAMP = "2026-09-01T12:00:00+00:00"


def rows(data):
    return list(csv.DictReader(StringIO(data.decode("utf-8-sig"), newline="")))


def golden_run():
    config = replace(load_config(ROOT / "configs/example.json"),
                     start_urls=(A + "/", A + "/media/7"))
    fixtures = {
        A + "/": OfflineResponse(200, "text/html", (
            ("/media/7", "Budget"), ("/media/7", "Download"), ("/media/8", "Minutes"),
            ("/admin/x", "View PDF"), ("/page", "View PDF"), ("mailto:info", "Email"),
        ), title="Boards, Alder Brook", effective_url=A + "/boards/"),
        A + "/media/7": OfflineResponse(200, "application/pdf", filename="budget.pdf",
                                        content_length="512"),
        A + "/media/8": OfflineResponse(404, "text/html"),
    }
    return OfflineCrawler(config, fixtures, clock=lambda: STAMP).run()


class OutputTests(unittest.TestCase):
    def test_out01_header_only(self):
        run = OfflineCrawler(load_config(ROOT / "configs/example.json"), {})
        for name, data in serialize_inventory(run).items():
            if name.endswith(".csv"):
                self.assertEqual(len(data.splitlines()), 1)
                self.assertEqual(rows(data), [])

    def test_out02_historical_csv_schema(self):
        schema = ROOT / "tests/fixtures/historical-schema.json"
        expected = json.loads(schema.read_text(encoding="utf-8"))
        fields = {"pages.csv": PAGE_FIELDS, "documents.csv": DOCUMENT_FIELDS, "links.csv": LINK_FIELDS}
        self.assertEqual(set(expected), set(fields))
        artifacts = serialize_inventory(golden_run())
        for name, actual in fields.items():
            with self.subTest(name=name):
                self.assertEqual(list(actual), expected[name])
                stream = StringIO(artifacts[name].decode("utf-8-sig"), newline="")
                self.assertEqual(next(csv.reader(stream)), expected[name])

    def test_out03_encoding(self):
        for name, data in serialize_inventory(golden_run()).items():
            if name.endswith(".csv"):
                self.assertTrue(data.startswith(b"\xef\xbb\xbf"))
                self.assertTrue(data.endswith(b"\r\n"))
                self.assertNotIn(b"\n", data.replace(b"\r\n", b""))

    def test_out04_unicode(self):
        run = golden_run()
        run.pages[A + "/"].title = "Conseil — Été 水"
        result = serialize_inventory(run)
        self.assertEqual(rows(result["links.csv"])[0]["source_page_title"], "Conseil — Été 水")

    def test_out05_raw_text_and_quoting(self):
        run = golden_run()
        title = '=SUM(1,2) "quoted"\r\nline two'
        run.pages[A + "/"].title = title
        run.documents[A + "/media/7"].filename = "+test.pdf"
        result = serialize_inventory(run)
        self.assertEqual(rows(result["pages.csv"])[0]["title"], title)
        self.assertEqual(rows(result["links.csv"])[0]["source_page_title"], title)
        self.assertEqual(rows(result["documents.csv"])[0]["filename"], "+test.pdf")

    def test_out06_golden_bytes(self):
        result = serialize_inventory(golden_run())
        self.assertEqual(set(result), {"pages.csv", "documents.csv", "links.csv",
                                       "provenance.csv", "summary.txt"})
        for name, actual in result.items():
            with self.subTest(name=name):
                self.assertEqual(actual, (GOLDEN / name).read_bytes())

    def test_out07_collection_order(self):
        run = golden_run()
        expected = serialize_inventory(run)
        for mapping in (run.documents, run.doc_sources, run.destinations, run.pages):
            items = list(mapping.items())
            mapping.clear()
            mapping.update(reversed(items))
        self.assertEqual(serialize_inventory(run), expected)

    def test_out08_no_clock_or_filesystem_during_serialization(self):
        run = golden_run()
        with patch("builtins.open", side_effect=AssertionError("file access")), \
                patch("pathlib.Path.open", side_effect=AssertionError("path access")):
            self.assertEqual(serialize_inventory(run), serialize_inventory(run))
        self.assertEqual(serialize_inventory(run), serialize_inventory(golden_run()))

    def test_missing_values(self):
        result = serialize_inventory(golden_run())
        failed = rows(result["documents.csv"])[1]
        self.assertEqual((failed["content_length"], failed["last_modified"], failed["filename"]),
                         ("", "", ""))
        self.assertEqual(rows(result["links.csv"])[2]["source_page_title"], "")

    def test_csv_preserves_formula_like_anchor(self):
        config = replace(load_config(ROOT / "configs/example.json"), start_urls=(A + "/",))
        label = '=SUM(1,2)'
        run = OfflineCrawler(config, {A + "/": OfflineResponse(
            200, "text/html", (("/file.pdf", label),))}).run()
        result = serialize_inventory(run)
        self.assertEqual(rows(result["links.csv"])[0]["link_text"], label)
        self.assertEqual(rows(result["documents.csv"])[0]["first_seen_link_text"], label)

    def test_cross_process_bytes(self):
        script = """
from tests.test_outputs import golden_run, GOLDEN
from crawler_output import serialize_inventory
for name, data in serialize_inventory(golden_run()).items():
    if data != (GOLDEN / name).read_bytes():
        raise RuntimeError(name)
"""
        for seed in ("1", "37", "4294967295"):
            with self.subTest(seed=seed):
                subprocess.run([sys.executable, "-BS", "-c", script], cwd=ROOT,
                               env=dict(os.environ, PYTHONHASHSEED=seed), check=True)
