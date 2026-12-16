"""Offline inventory reporting and in-memory serialization.

Canonical CSV fields retain untrusted text. Spreadsheet programs may interpret
it as formulas. A separate spreadsheet-safe export is required before production
delivery to municipal users. No artifact is published by this module.
"""

import csv
from dataclasses import dataclass
from io import StringIO
from urllib.parse import urlparse

from municipal_crawler import DOC_CONTENT_TYPES, OfflineCrawler

PAGE_FIELDS = (
    "url", "title", "status", "content_type", "fetched_at", "outgoing_internal_links",
    "document_links", "excluded_view_pdf_links", "notes",
)
DOCUMENT_FIELDS = (
    "url", "media_id", "document_type", "status", "content_type", "filename",
    "content_length", "last_modified", "first_seen_from", "first_seen_link_text",
    "first_seen_at", "source_page_count", "notes",
)
LINK_FIELDS = (
    "document_url", "document_type", "media_id", "source_page_url",
    "source_page_title", "source_category", "link_text",
)
PROVENANCE_FIELDS = (
    "resource_kind", "requested_url", "effective_url", "status", "content_type",
    "resolution_status",
)


@dataclass(frozen=True)
class Metrics:
    queue_exhausted: bool
    page_limit_reached: bool
    document_limit_reached: bool
    discovered: int
    attempted: int
    pending: int
    html: int
    direct_responses: int
    other_pages: int
    candidates: int
    dedicated: int
    direct_inspections: int
    inspected: int
    confirmed: int
    confirmed_pdfs: int
    inspected_unresolved: int
    deferred: int
    unresolved: int
    linked_pages: int
    effective_linked_pages: int
    synthetic: int
    pairs: int
    relationships: int
    route_exclusions: int
    text_exclusions: int
    invalid_links: int


def metrics(run: OfflineCrawler) -> Metrics:
    """Check stable in-memory reporting totals only. Untrusted checkpoints require separate validation."""
    pages, docs = run.pages, run.documents
    checked, deferred = run.checked_docs, run.deferred_docs
    pending = run.pending_pages
    limits = run.config.crawl
    if (run.discovered_pages != len(pages) + len(pending)
            or len(set(pending)) != len(pending) or not pages.keys().isdisjoint(pending)
            or len(pages) > limits.max_pages):
        raise ValueError("Inconsistent page accounting")

    if (run.route_exclusions < 0 or run.invalid_links < 0
            or any(p.excluded_view_pdf_links < 0 for p in pages.values())):
        raise ValueError("Inconsistent exclusion accounting")

    html = {u for u, p in pages.items() if p.status == 200 and p.content_type == "text/html"}
    direct = {u for u, p in pages.items() if p.content_type in DOC_CONTENT_TYPES}
    confirmed = {u for u, d in docs.items() if d.confirmed}
    if (checked | deferred != docs.keys() or checked & deferred or not confirmed <= checked
            or run.direct_inspections != direct & checked or not direct <= docs.keys()
            or len(checked) > limits.max_documents
            or (deferred and len(checked) != limits.max_documents)):
        raise ValueError("Inconsistent document accounting")

    for url, doc in docs.items():
        expected = DOC_CONTENT_TYPES[doc.content_type] if doc.confirmed else "unknown"
        if doc.document_type != expected or (url in deferred and (doc.status or doc.content_type)):
            raise ValueError("Inconsistent document evidence")

    # Historical source_page_count includes requested self-references for direct
    # seeds. Only real anchors contribute to the management count of linked pages.
    if run.doc_sources.keys() != docs.keys() or not run.synthetic_sources <= docs.keys():
        raise ValueError("Inconsistent source inventory")
    linked = set()
    pairs = relationships = 0
    for url, sources in run.doc_sources.items():
        requested = {source for source, _ in sources}
        if not sources or docs[url].source_page_count != len(requested):
            raise ValueError("Inconsistent source count")
        if (docs[url].first_seen_from, docs[url].first_seen_link_text) not in sources:
            raise ValueError("Missing first-seen relationship")
        if url in run.synthetic_sources:
            if url in html or (url, "[direct]") not in sources:
                raise ValueError("Missing direct relationship")
            requested.remove(url)
        linked.update(requested)
        pairs += docs[url].source_page_count
        relationships += len(sources)
    if not linked <= html:
        raise ValueError("Linked source must be a successful HTML page")
    effective = {run.destinations["page", url][0] for url in linked}
    return Metrics(
        queue_exhausted=not pending,
        page_limit_reached=len(pages) == limits.max_pages,
        document_limit_reached=len(checked) == limits.max_documents,
        discovered=run.discovered_pages, attempted=len(pages), pending=len(pending),
        html=len(html), direct_responses=len(direct), other_pages=len(pages) - len(html | direct),
        candidates=len(docs), dedicated=len(checked - run.direct_inspections),
        direct_inspections=len(run.direct_inspections), inspected=len(checked),
        confirmed=len(confirmed),
        confirmed_pdfs=sum(docs[u].content_type == "application/pdf" for u in confirmed),
        inspected_unresolved=len(checked - confirmed), deferred=len(deferred),
        unresolved=len(docs) - len(confirmed),
        linked_pages=len(linked), effective_linked_pages=len(effective - {""}),
        synthetic=len(run.synthetic_sources), pairs=pairs, relationships=relationships,
        route_exclusions=run.route_exclusions,
        text_exclusions=sum(p.excluded_view_pdf_links for p in pages.values()),
        invalid_links=run.invalid_links,
    )


def format_summary(name, m):
    noun = "candidate" if m.candidates == 1 else "candidates"
    if m.unresolved == 0:
        unresolved = "None remain unresolved."
    elif m.unresolved == 1:
        unresolved = "1 candidate remains unresolved."
    else:
        unresolved = f"{m.unresolved} candidates remain unresolved."
    pending = "Page targets remain pending." if m.pending else "No page targets remain pending."
    limited = []
    if m.pending and m.page_limit_reached:
        limited.append("The page budget left targets unvisited.")
    if m.deferred:
        limited.append("The document budget deferred inspections.")
    impact = " ".join(limited) if limited else "Neither budget left work undone."
    return f"""{name} — Offline document inventory

Overview
The run found {m.candidates} unique document {noun}.
HTTP status and MIME type confirmed {m.confirmed}. {unresolved}
{pending} {impact}
Finishing the queue does not establish complete municipal coverage.

Execution conditions
Page queue exhausted: {'yes' if m.queue_exhausted else 'no'}
Page limit reached: {'yes' if m.page_limit_reached else 'no'}
Document inspection limit reached: {'yes' if m.document_limit_reached else 'no'}

Pages
Discovered page targets: {m.discovered}
Attempted page targets: {m.attempted}
Pending page targets: {m.pending}
Successful HTML responses: {m.html}
Direct document responses: {m.direct_responses}
Other page outcomes: {m.other_pages}

Documents
Unique document candidates: {m.candidates}
Dedicated inspections: {m.dedicated}
Direct response inspections: {m.direct_inspections}
Inspected documents: {m.inspected}
HTTP/MIME-confirmed documents: {m.confirmed}
Confirmed PDFs: {m.confirmed_pdfs}
Inspected unresolved candidates: {m.inspected_unresolved}
Budget-deferred candidates: {m.deferred}
Total unresolved candidates: {m.unresolved}

Sources
Actual linked source pages: {m.linked_pages}
Known effective linked pages: {m.effective_linked_pages}
Synthetic direct relationships: {m.synthetic}
Document-source pairs including direct: {m.pairs}
Link-text relationships including direct: {m.relationships}

Excluded anchor occurrences
Route exclusions: {m.route_exclusions}
Link-text exclusions: {m.text_exclusions}
Invalid or unauthorized links: {m.invalid_links}

Confirmation requires HTTP 200 and a recognized document MIME type.
File contents, accessibility and municipal inventory completeness are unverified.
"""


def _csv(fields, rows):
    stream = StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\r\n")
    writer.writerow(fields)
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


def _table(fields, records):
    return _csv(fields, ([getattr(records[url], field) for field in fields]
                         for url in sorted(records)))


def _links(run):
    for url in sorted(run.doc_sources):
        doc = run.documents[url]
        for source, text in sorted(run.doc_sources[url]):
            page = run.pages.get(source)
            path = urlparse(source).path.strip("/")
            category = path.split("/")[0].lower() if path else "home"
            yield (url, doc.document_type, doc.media_id, source,
                   page.title if page else "", category, text)


def _provenance(run):
    # Changed means only that the two identities differ. No redirect chain is inferred.
    for kind, records in (("document", run.documents), ("page", run.pages)):
        for url in sorted(records):
            row = records[url]
            effective, outcome = run.destinations[kind, url]
            yield kind, url, effective, row.status, row.content_type, outcome


def serialize_inventory(run: OfflineCrawler) -> dict[str, bytes]:
    """Return deterministic artifact bytes without touching the filesystem."""
    report = metrics(run)
    return {
        "pages.csv": _table(PAGE_FIELDS, run.pages),
        "documents.csv": _table(DOCUMENT_FIELDS, run.documents),
        "links.csv": _csv(LINK_FIELDS, _links(run)),
        "provenance.csv": _csv(PROVENANCE_FIELDS, _provenance(run)),
        "summary.txt": format_summary(run.config.municipality.name, report).encode("utf-8"),
    }
