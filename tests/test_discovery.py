import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from crawler_config import load_config
from municipal_crawler import OfflineCrawler, OfflineResponse, is_candidate, media_id

ROOT = Path(__file__).resolve().parents[1]
A = "https://town-a.example"
B = "https://town-b.example"
PDF = OfflineResponse(200, "Application/PDF; charset=binary")


def html(*links, **kwargs):
    return OfflineResponse(200, "text/html; charset=UTF-8", links, **kwargs)


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.socket", side_effect=AssertionError("network")))
        self.a = load_config(ROOT / "configs/example.json")
        self.b = load_config(ROOT / "tests/fixtures/town_b.json")
        self.config = replace(self.a, start_urls=(A + "/",))

    def crawl(self, *links, responses=None):
        return OfflineCrawler(self.config, {A + "/": html(*links), **(responses or {})}).run()

    def test_doc01_extension(self):
        self.assertTrue(is_candidate(A + "/report.pdf", self.a))
        self.assertFalse(is_candidate(A + "/report.pdf", self.b))

    def test_doc02_uppercase(self):
        self.assertTrue(is_candidate(A + "/REPORT.PDF", self.a))

    def test_doc03_query(self):
        self.assertTrue(is_candidate(A + "/report.pdf?version=2", self.a))
        self.assertFalse(is_candidate(A + "/view?file=x.pdf", self.a))

    def test_doc04_route(self):
        for path in ("/media", "/media/", "/media/123"):
            self.assertTrue(is_candidate(A + path, self.a))
        self.assertFalse(is_candidate(A + "/mediator/123", self.a))

    def test_doc05_unconfigured_route(self):
        self.assertFalse(is_candidate(B + "/media/123", self.b))

    def test_doc06_excluded_route_precedes_extension(self):
        run = self.crawl(("/admin/report.pdf", "Report"), ("/search/1", "Search"))
        self.assertEqual(list(run.pages), [A + "/"])
        self.assertFalse(run.documents)

    def test_doc07_excluded_label_precedes_route(self):
        run = self.crawl(("/media/123", " VIEW  pdf\nOF page "), ("/news", "View PDF"))
        self.assertEqual(run.pages[A + "/"].excluded_view_pdf_links, 2)
        self.assertFalse(run.documents)
        self.assertEqual(len(run.pages), 1)

    def test_doc08_duplicate(self):
        run = self.crawl(("/media/1", "A B"), ("/media/1#top", " A  B "))
        self.assertEqual(len(run.documents), 1)
        self.assertEqual(run.checked_docs, {A + "/media/1"})
        self.assertEqual(run.doc_sources[A + "/media/1"], {(A + "/", "A B")})

    def test_doc09_distinct_text(self):
        run = self.crawl(("/media/1", "First"), ("/media/1", "Second"))
        row = run.documents[A + "/media/1"]
        self.assertEqual((row.source_page_count, row.first_seen_link_text), (1, "First"))
        self.assertEqual(len(run.doc_sources[row.url]), 2)

    def report(self, response):
        url = A + "/report.pdf"
        return self.crawl(("/report.pdf", "Report"), responses={url: response}).documents[url]

    def test_doc10_confirmed_pdf(self):
        row = self.report(PDF)
        self.assertTrue(row.confirmed)
        self.assertEqual((row.content_type, row.document_type), ("application/pdf", "pdf"))

    def test_doc11_failure(self):
        row = self.report(OfflineResponse(404, "application/pdf"))
        self.assertFalse(row.confirmed)
        self.assertEqual(row.document_type, "unknown")

    def test_doc12_html_instead_of_pdf(self):
        self.assertFalse(self.report(html()).confirmed)

    def test_doc13_optional_identifier(self):
        url = A + "/media/42/download?x=1"
        self.assertEqual(media_id(url, None), "")
        self.assertEqual(media_id(url, "/media"), "42")
        self.assertEqual(media_id(url, "/med"), "")

    def test_doc14_direct_response(self):
        run = self.crawl(("/download", "Report"), ("/other", "More"), responses={
            A + "/download": PDF, A + "/other": html(("/download", "Copy"))})
        row = run.documents[A + "/download"]
        self.assertTrue(row.confirmed)
        self.assertEqual(row.source_page_count, 2)
        self.assertEqual(run.doc_sources[row.url], {(A + "/", "Report"), (A + "/other", "Copy")})

    def test_two_municipalities(self):
        second = self.a.start_urls[1]
        fixtures = {
            A + "/": html(("/media/101", "Budget"), ("/files/get/9", "Other"),
                          (B + "/council/", "Outside"), ("/admin/a.pdf", "Admin")),
            second: html(("/minutes.pdf", "Minutes")),
            A + "/media/101": PDF,
            B + "/council/": html(("/files/get/9", "Budget"), ("/media/101", "Other"),
                                  ("/private/info.txt", "Private"), ("/copy.txt", "Print copy")),
            B + "/files/get/9": OfflineResponse(200, "text/plain"),
            "https://www.town-a.example/minutes.pdf": PDF,
        }
        a, b = (OfflineCrawler(cfg, fixtures).run() for cfg in (self.a, self.b))
        self.assertEqual(list(a.pages), [A + "/", second, A + "/files/get/9"])
        self.assertEqual(list(b.pages), [B + "/council/", B + "/media/101"])
        self.assertEqual([(d.media_id, d.document_type) for d in a.documents.values()],
                         [("101", "pdf"), ("", "pdf")])
        self.assertEqual([(d.media_id, d.document_type) for d in b.documents.values()],
                         [("9", "text")])

    def test_golden_inventory(self):
        run = self.crawl(("/finance/", "Finance"), ("/meetings/", "Meetings"),
                         ("/admin/", "Admin"), responses={
            A + "/finance/": html(("/media/101", "Annual Report"),
                                  ("/media/101", "Download Report"), ("/forms/tax.pdf", "Tax Form")),
            A + "/meetings/": html(("/media/101", "Annual Report"), ("/media/102", "Minutes")),
            A + "/media/101": PDF, A + "/forms/tax.pdf": PDF,
            A + "/media/102": OfflineResponse(404, "text/html")})
        self.assertEqual((len(run.pages), len(run.documents)), (3, 3))
        self.assertEqual(sum(row.confirmed for row in run.documents.values()), 2)
        self.assertEqual(sum(map(len, run.doc_sources.values())), 5)
        self.assertEqual(run.documents[A + "/media/101"].source_page_count, 2)

    def test_limits_and_cycles(self):
        self.config = replace(self.config, crawl=replace(self.config.crawl, max_pages=2,
                                                         max_documents=1))
        run = self.crawl(("/", "Cycle"), ("/a", "A"), ("/a#top", "A"), ("/b", "B"),
                         ("/one.pdf", "One"), ("/two.pdf", "Two"), responses={
            A + "/one.pdf": PDF, A + "/two.pdf": PDF, A + "/a": html(("/two.pdf", "Copy"))})
        self.assertEqual(list(run.pages), [A + "/", A + "/a"])
        self.assertEqual(run.checked_docs, {A + "/one.pdf"})
        row = run.documents[A + "/two.pdf"]
        self.assertFalse(row.confirmed)
        self.assertIn("limit", row.notes)
        self.assertEqual(row.source_page_count, 2)

    def test_effective_page(self):
        final = "https://www.town-a.example/boards/"
        run = OfflineCrawler(self.config, {A + "/": html(("minutes.pdf", "Minutes"),
                                                        effective_url=final)}).run()
        self.assertEqual(run.doc_sources[final + "minutes.pdf"], {(A + "/", "Minutes")})

    def test_invalid_effective_destinations(self):
        for target in (B + "/", A + "/admin/", "https://[", ""):
            run = OfflineCrawler(self.config, {A + "/": html(("/a.pdf", "A"),
                                                            effective_url=target)}).run()
            self.assertFalse(run.documents)
            self.assertFalse(self.report(replace(PDF, effective_url=target)).confirmed)

    def test_missing_fixture(self):
        run = self.crawl(("/a.pdf", "A"), ("/page", "Page"))
        self.assertFalse(run.documents[A + "/a.pdf"].confirmed)
        self.assertEqual(run.pages[A + "/page"].status, 0)

    def test_direct_seed(self):
        run = OfflineCrawler(self.config, {A + "/": PDF}).run()
        self.assertEqual(run.doc_sources[A + "/"], {(A + "/", "[direct]")})

    def test_cli_closed(self):
        args = [sys.executable, "-BS", str(ROOT / "municipal_crawler.py"),
                "--config", str(ROOT / "configs/example.json")]
        result = subprocess.run(args, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("Live crawling is disabled", result.stderr)
        self.assertIn("Valid configuration", subprocess.check_output(args + ["--validate-only"],
                                                                     text=True))

    def test_document_seeds_share_budget(self):
        seeds = (A + "/one.pdf", A + "/one.pdf#duplicate", A + "/two.pdf")
        cfg = replace(self.config, start_urls=seeds, crawl=replace(self.config.crawl, max_documents=1))
        run = OfflineCrawler(cfg, {url: PDF for url in seeds}).run()
        self.assertEqual(run.checked_docs, {seeds[0]})
        self.assertFalse(run.pages)
        self.assertEqual(len(run.documents), 2)
        self.assertFalse(run.documents[seeds[2]].confirmed)

    def test_mime_overrides_suffix(self):
        row = self.report(OfflineResponse(200, "text/plain", filename="budget.txt",
                                          content_length="100", last_modified="yesterday"))
        self.assertEqual((row.document_type, row.filename, row.content_length, row.last_modified),
                         ("text", "budget.txt", "100", "yesterday"))

    def test_failure_consumes_page_budget(self):
        cfg = replace(self.a, crawl=replace(self.a.crawl, max_pages=1))
        run = OfflineCrawler(cfg, {A + "/": OfflineResponse(403, "text/html",
                                                           (("/bad.pdf", "bad"),))}).run()
        self.assertEqual(list(run.pages), [A + "/"])
        self.assertEqual(run.pages[A + "/"].status, 403)
        self.assertFalse(run.documents)

    def test_direct_response_after_dedicated_budget_spent(self):
        self.config = replace(self.config, crawl=replace(self.config.crawl, max_documents=1))
        run = self.crawl(("/direct", "Copy"), ("/first.pdf", "First"),
                         responses={A + "/direct": PDF, A + "/first.pdf": PDF})
        self.assertEqual(run.checked_docs, {A + "/first.pdf"})
        self.assertEqual(run.pages[A + "/direct"].content_type, "application/pdf")
        self.assertFalse(run.documents[A + "/direct"].confirmed)
        self.assertIn("limit", run.documents[A + "/direct"].notes)
        self.assertEqual(run.doc_sources[A + "/direct"], {(A + "/", "Copy")})

    def test_direct_response_uses_one_slot_without_second_lookup(self):
        cfg = replace(self.config, crawl=replace(self.config.crawl, max_documents=1))
        crawler = OfflineCrawler(cfg, {
            A + "/": html(("/direct", "First"), ("/direct", "Copy"), ("/next", "Next")),
            A + "/direct": PDF,
            A + "/next": html(("/later.pdf", "Later")),
            A + "/later.pdf": PDF,
        })
        with patch.object(crawler, "_navigate", wraps=crawler._navigate) as lookup:
            run = crawler.run()
        self.assertEqual([c.args[0] for c in lookup.call_args_list],
                         [A + "/", A + "/direct", A + "/next"])
        self.assertEqual(run.checked_docs, {A + "/direct"})
        self.assertTrue(run.documents[A + "/direct"].confirmed)
        self.assertFalse(run.documents[A + "/later.pdf"].confirmed)

    def test_two_requested_sources_share_effective_page(self):
        final = "https://www.town-a.example/boards//index.html?x=1"
        page = html(("report%20A.pdf?b=2&a=1", "Report"), effective_url=final)
        run = self.crawl(("/old", "Old"), ("/new", "New"),
                         responses={A + "/old": page, A + "/new": page})
        target = "https://www.town-a.example/boards//report%20A.pdf?b=2&a=1"
        self.assertEqual(run.doc_sources[target], {(A + "/old", "Report"), (A + "/new", "Report")})
        self.assertEqual(run.documents[target].first_seen_from, A + "/old")
        self.assertEqual(run.documents[target].source_page_count, 2)
