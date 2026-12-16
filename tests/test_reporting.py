import unittest
from dataclasses import replace
from pathlib import Path

from crawler_config import load_config
from crawler_output import metrics, serialize_inventory
from municipal_crawler import OfflineCrawler, OfflineResponse
from tests.test_outputs import golden_run, rows

ROOT = Path(__file__).resolve().parents[1]
A = "https://town-a.example"
PDF = OfflineResponse(200, "application/pdf")


def html(*links, **kwargs):
    return OfflineResponse(200, "text/html", links, **kwargs)


class ReportingTests(unittest.TestCase):
    def setUp(self):
        self.cfg = replace(load_config(ROOT / "configs/example.json"), start_urls=(A + "/",))

    def crawl(self, *links, fixtures=None, **limits):
        cfg = replace(self.cfg, crawl=replace(self.cfg.crawl, **limits))
        return OfflineCrawler(cfg, {A + "/": html(*links), **(fixtures or {})}).run()

    def test_rpt01_page_outcomes(self):
        run = self.crawl(("/bad", "Bad"), ("/unknown", "Unknown"), ("/missing", "Missing"),
                         fixtures={A + "/bad": OfflineResponse(500, "text/html"),
                                   A + "/unknown": OfflineResponse(200, "image/png")})
        m = metrics(run)
        self.assertEqual((m.attempted, m.html, m.other_pages, m.direct_responses), (4, 1, 3, 0))

    def test_rpt02_html_at_pdf_url(self):
        m = metrics(self.crawl(("/a.pdf", "A"), fixtures={A + "/a.pdf": html()}))
        self.assertEqual((m.confirmed, m.inspected_unresolved), (0, 1))

    def test_rpt03_error_with_pdf_mime(self):
        m = metrics(self.crawl(("/direct", "A"), fixtures={A + "/direct": replace(PDF, status=403)}))
        self.assertEqual((m.direct_responses, m.direct_inspections, m.confirmed_pdfs), (1, 1, 0))

    def test_rpt04_non_pdf(self):
        m = metrics(self.crawl(("/media/1", "A"), fixtures={A + "/media/1": OfflineResponse(200, "text/plain")}))
        self.assertEqual((m.confirmed, m.confirmed_pdfs), (1, 0))

    def test_rpt05_shared_budget(self):
        run = self.crawl(("/a.pdf", "A"), ("/direct", "B"),
                         fixtures={A + "/a.pdf": PDF, A + "/direct": PDF}, max_documents=2)
        m = metrics(run)
        self.assertEqual((m.dedicated, m.direct_inspections, m.inspected, m.confirmed), (1, 1, 2, 2))
        self.assertTrue(m.document_limit_reached)
        self.assertEqual(m.deferred, 0)

    def test_rpt06_queue_continues_with_deferred_documents(self):
        run = self.crawl(("/missing.pdf", "A"), ("/direct", "B"), ("/later", "Later"),
                         fixtures={A + "/direct": PDF, A + "/later": html(("/last.pdf", "C"))},
                         max_documents=1)
        m = metrics(run)
        self.assertEqual((m.attempted, m.direct_responses, m.direct_inspections), (3, 1, 0))
        self.assertEqual((m.candidates, m.inspected_unresolved, m.deferred, m.unresolved), (3, 1, 2, 3))
        self.assertTrue(m.queue_exhausted and m.document_limit_reached)
        self.assertFalse(m.page_limit_reached)
        self.assertEqual(run.destinations["document", A + "/direct"], ("", "unavailable"))
        self.assertEqual(run.destinations["page", A + "/direct"], (A + "/direct", "unchanged"))

    def test_rpt07_duplicate_labels(self):
        m = metrics(self.crawl(("/a.pdf", "Report"), ("/a.pdf", "Report"), ("/a.pdf", "Copy")))
        self.assertEqual((m.linked_pages, m.pairs, m.relationships), (1, 1, 2))

    def test_rpt08_exclusion_precedence(self):
        m = metrics(self.crawl(("/admin/a.pdf", "View PDF"), ("/admin/a.pdf", "View PDF"),
                               ("https://town-b.example/admin", "View PDF"), ("/ok", "View PDF")))
        self.assertEqual((m.route_exclusions, m.text_exclusions, m.invalid_links), (2, 1, 1))

    def test_rpt09_legacy_counter(self):
        self.cfg = replace(self.cfg, exclude=replace(self.cfg.exclude, link_text=("Print copy",)))
        result = serialize_inventory(self.crawl(("/a", "Print copy"), ("/admin", "Print copy")))
        self.assertEqual(rows(result["pages.csv"])[0]["excluded_view_pdf_links"], "1")
        self.assertIn(b"Link-text exclusions: 1", result["summary.txt"])

    def test_rpt10_invariants(self):
        m = metrics(golden_run())
        self.assertEqual(m.discovered, m.attempted + m.pending)
        self.assertEqual(m.attempted, m.html + m.direct_responses + m.other_pages)
        self.assertEqual(m.inspected, m.dedicated + m.direct_inspections)
        self.assertEqual(m.candidates, m.inspected + m.deferred)
        self.assertEqual(m.inspected, m.confirmed + m.inspected_unresolved)
        self.assertEqual(m.unresolved, m.inspected_unresolved + m.deferred)
        self.assertEqual(m.candidates, m.confirmed + m.unresolved)

    def test_reject_inconsistent_evidence(self):
        run = golden_run()
        run.checked_docs.clear()
        with self.assertRaisesRegex(ValueError, "document accounting"):
            serialize_inventory(run)

    def test_pending_and_page_limit(self):
        m = metrics(self.crawl(("/a", "A"), ("/b", "B"), ("/a#x", "A"), max_pages=1))
        self.assertEqual((m.discovered, m.attempted, m.pending), (3, 1, 2))
        self.assertFalse(m.queue_exhausted)
        self.assertTrue(m.page_limit_reached)

    def test_prv01_unchanged(self):
        result = serialize_inventory(self.crawl())
        row = rows(result["provenance.csv"])[0]
        self.assertEqual(row["requested_url"], row["effective_url"])
        self.assertEqual(row["resolution_status"], "unchanged")

    def test_prv02_aliases(self):
        page = html(("/d.pdf", "D"), effective_url=A + "/final")
        run = self.crawl(("/x", "X"), ("/y", "Y"), fixtures={A + "/x": page, A + "/y": page})
        m = metrics(run)
        self.assertEqual((m.linked_pages, m.effective_linked_pages, m.pairs), (2, 1, 2))
        self.assertEqual(run.documents[A + "/d.pdf"].source_page_count, 2)

    def test_prv03_effective_base(self):
        run = OfflineCrawler(self.cfg, {A + "/": html(("x.pdf", "Doc"), effective_url=A + "/files/")}).run()
        result = serialize_inventory(run)
        link = rows(result["links.csv"])[0]
        self.assertEqual((link["document_url"], link["source_page_url"]), (A + "/files/x.pdf", A + "/"))
        self.assertEqual(rows(result["provenance.csv"])[1]["resolution_status"], "changed")

    def test_prv04_rejected_evidence(self):
        for bad in ("https://fake@town-a.example/", "https://town-b.example/", A + "/admin/rejected-path"):
            run = self.crawl(("/a.pdf", "A"), ("/page", "P"), fixtures={
                A + "/a.pdf": replace(PDF, effective_url=bad),
                A + "/page": html(("/bad.pdf", "Bad"), effective_url=bad, title=bad)})
            m = metrics(run)
            self.assertEqual((m.html, m.confirmed, m.candidates), (1, 0, 1))
            result = serialize_inventory(run)
            self.assertNotIn(bad.encode(), b"".join(result.values()))
            rejected = [r for r in rows(result["provenance.csv"]) if r["resolution_status"] == "rejected"]
            self.assertEqual(len(rejected), 2)
            self.assertTrue(all(r["effective_url"] == "" and r["status"] == "0" for r in rejected))

    def test_prv05_synthetic_seed_only(self):
        run = OfflineCrawler(self.cfg, {A + "/": PDF}).run()
        m = metrics(run)
        self.assertEqual((m.linked_pages, m.effective_linked_pages, m.synthetic, m.pairs), (0, 0, 1, 1))
        self.assertEqual(run.documents[A + "/"].source_page_count, 1)

    def test_real_direct_label(self):
        m = metrics(self.crawl(("/x.pdf", "[direct]")))
        self.assertEqual((m.linked_pages, m.synthetic), (1, 0))

    def test_document_aliases_stay_separate(self):
        response = replace(PDF, effective_url=A + "/same.pdf")
        run = self.crawl(("/x.pdf", "X"), ("/y.pdf", "Y"),
                         fixtures={A + "/x.pdf": response, A + "/y.pdf": response})
        self.assertEqual(metrics(run).confirmed, 2)
        output = rows(serialize_inventory(run)["provenance.csv"])
        self.assertEqual([r["effective_url"] for r in output[:2]], [A + "/same.pdf"] * 2)

    def test_page_limit_can_coincide_with_queue_exhaustion(self):
        m = metrics(self.crawl(max_pages=1))
        self.assertTrue(m.queue_exhausted and m.page_limit_reached)
        self.assertEqual(m.pending, 0)

    def test_missing_response_provenance(self):
        result = serialize_inventory(self.crawl(("/missing.pdf", "Missing")))
        row = rows(result["provenance.csv"])[0]
        self.assertEqual((row["resolution_status"], row["effective_url"], row["status"]),
                         ("unavailable", "", "0"))

    def test_overview_both_budgets_block_work(self):
        run = self.crawl(("/a.pdf", "A"), ("/b.pdf", "B"), ("/next", "Next"),
                         max_pages=1, max_documents=1)
        overview = serialize_inventory(run)["summary.txt"].decode().split("Execution conditions")[0]
        self.assertIn("Page targets remain pending.", overview)
        self.assertIn("The page budget left targets unvisited.", overview)
        self.assertIn("The document budget deferred inspections.", overview)

    def test_overview_limits_reached_without_blocking(self):
        run = self.crawl(("/a.pdf", "A"), max_pages=1, max_documents=1)
        text = serialize_inventory(run)["summary.txt"].decode()
        self.assertIn("1 unique document candidate.", text)
        self.assertIn("Neither budget left work undone.", text)
        self.assertIn("Page limit reached: yes", text)
        self.assertIn("Document inspection limit reached: yes", text)

    def test_direct_label_and_seed_with_shared_effective_destination(self):
        for path in ("/seed.pdf", "/download"):
            doc = A + path
            for seeds in ((A + "/", doc), (doc, A + "/")):
                cfg = replace(self.cfg, start_urls=seeds)
                page = html((path, " [direct] "), (path, "[direct]"), effective_url=doc)
                run = OfflineCrawler(cfg, {A + "/": page, doc: PDF}).run()
                self.assertEqual(run.doc_sources[doc], {(doc, "[direct]"), (A + "/", "[direct]")})
                m = metrics(run)
                self.assertEqual((m.synthetic, m.linked_pages, m.pairs, m.relationships), (1, 1, 2, 2))

    def test_rejected_metadata_never_serialized(self):
        target = "https://outside.example/rejected"
        marker = "REJECTED-METADATA"
        run = self.crawl(("/d.pdf", "D"), ("/p", "P"), fixtures={
            A + "/d.pdf": replace(PDF, effective_url=target, filename=marker,
                                   last_modified=marker, content_length=marker),
            A + "/p": html(("/" + marker, marker), title=marker, effective_url=target)})
        for data in serialize_inventory(run).values():
            self.assertNotIn(marker.encode(), data)
            self.assertNotIn(target.encode(), data)

    def test_inconsistent_counts_and_evidence_rejected(self):
        for corrupt in (lambda r: setattr(r, "invalid_links", -1),
                        lambda r: setattr(r.documents[A + "/media/7"], "document_type", "unknown"),
                        lambda r: setattr(r.documents[A + "/media/7"], "first_seen_from", "missing"),
                        lambda r: setattr(r.documents[A + "/media/8"], "source_page_count", 2)):
            run = golden_run()
            corrupt(run)
            with self.assertRaises(ValueError):
                serialize_inventory(run)
