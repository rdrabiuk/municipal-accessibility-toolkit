"""Municipal discovery over supplied offline responses. No live transport."""

import argparse
import re
from collections import defaultdict, deque
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from types import MappingProxyType
from urllib.parse import unquote, urlsplit

from crawler_config import ConfigError, CrawlerConfig, load_config

DOC_CONTENT_TYPES = {
    "application/pdf": "pdf",
    "application/msword": "word",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "word",
    "application/vnd.ms-excel": "excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "excel",
    "application/vnd.ms-powerpoint": "powerpoint",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "powerpoint",
    "application/rtf": "rtf",
    "text/rtf": "rtf",
    "text/plain": "text",
}


@dataclass
class PageRow:
    url: str
    title: str = ""
    status: int = 0
    content_type: str = ""
    fetched_at: str = ""
    outgoing_internal_links: int = 0
    document_links: int = 0
    excluded_view_pdf_links: int = 0
    notes: str = ""


@dataclass
class DocumentRow:
    url: str
    media_id: str = ""
    document_type: str = "unknown"
    status: int = 0
    content_type: str = ""
    filename: str = ""
    content_length: str = ""
    last_modified: str = ""
    first_seen_from: str = ""
    first_seen_link_text: str = ""
    first_seen_at: str = ""
    source_page_count: int = 0
    notes: str = ""

    @property
    def confirmed(self) -> bool:
        """HTTP and MIME evidence only. File bytes and accessibility are unchecked."""
        return self.status == 200 and self.content_type in DOC_CONTENT_TYPES


@dataclass(frozen=True)
class OfflineResponse:
    status: int
    content_type: str = ""
    links: tuple[tuple[str, str], ...] = ()
    title: str = ""
    effective_url: str | None = None
    filename: str = ""
    content_length: str = ""
    last_modified: str = ""


def _snapshot_responses(responses):
    """Detach ordered anchor pairs and reject mutable or incompatible scalars."""
    snapshot = {}
    for url, response in responses.items():
        if type(url) is not str or type(response) is not OfflineResponse:
            raise TypeError("Expected URL strings mapped to OfflineResponse values")
        strings = (response.content_type, response.title, response.filename,
                   response.content_length, response.last_modified)
        if (type(response.status) is not int or any(type(v) is not str for v in strings)
                or response.effective_url is not None and type(response.effective_url) is not str):
            raise TypeError("Invalid offline response metadata")
        if type(response.links) not in (tuple, list):
            raise TypeError("Expected an ordered collection of anchors")
        links = []
        for pair in response.links:
            if type(pair) not in (tuple, list) or len(pair) != 2:
                raise TypeError("Expected an href and label pair")
            href, label = pair
            if type(href) is not str or type(label) is not str:
                raise TypeError("Expected string href and label")
            links.append((href, label))
        snapshot[url] = replace(response, links=tuple(links))
    return MappingProxyType(snapshot)


def _matches(path, prefixes):
    return any(path == prefix or path.startswith(prefix + "/") for prefix in prefixes)


def _resolve_path(path):
    """Remove dot segments without collapsing significant empty segments."""
    segments = []
    for part in path.split("/")[1:]:
        if part == "..":
            if segments:
                segments.pop()
        elif part != ".":
            segments.append(part)
    if path.endswith(("/.", "/..")):
        segments.append("")
    return "/" + "/".join(segments)


def normalize_url(href: str, config: CrawlerConfig, base: str | None = None) -> str | None:
    """Return an in-scope HTTPS URL or None, retaining path and raw query spelling."""
    url = _resolve_url(href, config, base)
    return None if url and _excluded_route(url, config) else url


def _excluded_route(url, config):
    return _matches(unquote(urlsplit(url).path), config.exclude.path_prefixes)


def _resolve_url(href, config, base):
    """Validate syntax and authority before distinguishing route exclusions."""
    if not isinstance(href, str) or not href or re.search(r"[\s\\\x00-\x1f\x7f]", href):
        return None
    href = href.partition("#")[0]
    if href.startswith("///") or re.search(r"%(?![0-9a-fA-F]{2})", href):
        return None
    try:
        ref = urlsplit(href)
        query = "?" + ref.query if "?" in href else ""
        if href.startswith("//") and not (base and normalize_url(base, config)):
            return None
        if ref.scheme or href.startswith("//"):
            if ref.scheme not in ("", "https") or not ref.netloc:
                return None
            authority = ref
            path = ref.path
        elif base:
            parent = normalize_url(base, config)
            if not parent:
                return None
            authority = urlsplit(parent)
            path = ref.path or authority.path
            if not path.startswith("/"):
                path = authority.path.rpartition("/")[0] + "/" + path
            if not href and "?" in parent:
                query = "?" + authority.query
        else:
            return None
        host = authority.hostname
        if (not authority.netloc.isascii() or host not in config.allowed_hosts
                or authority.netloc.lower() not in (host, f"{host}:443")):
            return None
        path = _resolve_path(path)
        decoded = unquote(path, errors="strict")
    except ValueError:
        return None
    # Never reinterpret escaped delimiters or traversal as ordinary route text.
    if (re.search(r"%(?:2f|5c|25)", path, re.I) or re.search(r"[\x00-\x1f\x7f]", decoded)
            or any(part in (".", "..") for part in decoded.split("/"))):
        return None
    return f"https://{host}{path}{query}"


def is_candidate(url: str, config: CrawlerConfig) -> bool:
    """Classify an already normalized, in-scope link."""
    path = unquote(urlsplit(url).path)
    return (path.lower().endswith(config.documents.extensions)
            or _matches(path, config.documents.path_prefixes))


def media_id(url: str, prefix: str | None) -> str:
    path = unquote(urlsplit(url).path)
    if prefix and path.startswith(prefix + "/"):
        return path[len(prefix) + 1:].partition("/")[0]
    return ""


def _now():
    return datetime.now(timezone.utc).isoformat()


class OfflineCrawler:
    """One inventory per instance. Missing fixtures never fall back to a network."""

    def __init__(self, config: CrawlerConfig, responses: dict[str, OfflineResponse], *, clock=_now):
        self._clock = clock
        self._initialized = False
        self.config = config
        self._responses = _snapshot_responses(responses)
        self.pages: dict[str, PageRow] = {}
        self.documents: dict[str, DocumentRow] = {}
        self.doc_sources: dict[str, set[tuple[str, str]]] = defaultdict(set)
        self.checked_docs: set[str] = set()
        self.direct_inspections: set[str] = set()
        self.deferred_docs: set[str] = set()
        self.synthetic_sources: set[str] = set()
        # Only validated destinations are retained, keyed by kind and requested URL.
        self.destinations: dict[tuple[str, str], tuple[str, str]] = {}
        self.route_exclusions = 0
        self.invalid_links = 0
        self._queue = deque()
        # Preserve first-seen order in case a page returns a document MIME type.
        self._incoming = defaultdict(dict)
        self._excluded = {" ".join(s.split()).casefold() for s in config.exclude.link_text}

    @property
    def pending_pages(self):
        return tuple(self._queue)

    @property
    def discovered_pages(self):
        return len(self._incoming)

    def _navigate(self, url: str) -> OfflineResponse | None:
        return self._fixture_response(url)

    def _fixture_response(self, url: str) -> OfflineResponse | None:
        """Pure fixture lookup shared with offline checkpoint evidence checks."""
        response = self._responses.get(url)
        if response is None:
            return None
        effective = response.effective_url
        final = url if effective is None else normalize_url(effective, self.config)
        if not final:
            return None
        mime = response.content_type.partition(";")[0].strip().lower()
        return replace(response, effective_url=final, content_type=mime)

    def _destination(self, kind, url, response):
        if response is None or not response.status:
            final = ""
            status = "rejected" if response is None and url in self._responses else "unavailable"
        else:
            final = response.effective_url
            status = "unchanged" if final == url else "changed"
        self.destinations[kind, url] = (final, status)

    def _inspect(self, row: DocumentRow, evidence: OfflineResponse | None):
        if len(self.checked_docs) >= self.config.crawl.max_documents:
            self.deferred_docs.add(row.url)
            self.destinations["document", row.url] = ("", "unavailable")
            row.notes = "Document inspection limit reached"
            return
        self.checked_docs.add(row.url)
        if evidence is not None:
            self.direct_inspections.add(row.url)
        response = evidence or self._navigate(row.url)
        self._document_evidence(row, response)

    def _document_evidence(self, row, response):
        self._destination("document", row.url, response)
        if response is None:
            row.notes = "Missing fixture or invalid effective URL"
            return
        row.status = response.status
        row.content_type = response.content_type
        row.filename = response.filename
        row.content_length = response.content_length
        row.last_modified = response.last_modified
        if row.confirmed:
            row.document_type = DOC_CONTENT_TYPES[row.content_type]
        else:
            row.notes = "Unresolved response"

    def _record(self, url, source, text, evidence=None, *, synthetic=False):
        if synthetic:
            self.synthetic_sources.add(url)
        if url not in self.documents:
            row = DocumentRow(
                url=url, media_id=media_id(url, self.config.documents.media_id_prefix),
                first_seen_from=source, first_seen_link_text=text, first_seen_at=self._clock(),
            )
            self.documents[url] = row
            self._inspect(row, evidence)
        sources = self.doc_sources[url]
        sources.add((source, text))
        self.documents[url].source_page_count = len({page for page, _ in sources})

    def _discover(self, url, source, text, *, synthetic=False):
        if url in self.documents or is_candidate(url, self.config):
            self._record(url, source, text, synthetic=synthetic)
            return True
        if url not in self._incoming:
            self._queue.append(url)
        self._incoming[url][source, text] = synthetic
        return False

    def initialize(self):
        """Seed exactly once. Restored instances already contain their frontier."""
        if self._initialized:
            return
        for seed in self.config.start_urls:
            url = normalize_url(seed, self.config)
            if not url:
                raise ConfigError("start_urls contains an invalid or excluded seed")
            self._discover(url, url, "[direct]", synthetic=True)

        self._initialized = True

    @property
    def can_step(self):
        return bool(self._queue) and len(self.pages) < self.config.crawl.max_pages

    def step(self):
        """Process one page and all its discoveries. Discard this instance on failure."""
        if not self._initialized or not self.can_step:
            raise RuntimeError("No pending page within the initialized execution budget")
        url = self._queue.popleft()
        row = PageRow(url, fetched_at=self._clock())
        self.pages[url] = row
        response = self._navigate(url)
        self._destination("page", url, response)
        if response is None:
            row.notes = "Missing fixture or invalid effective URL"
            return
        row.status = response.status
        row.title = response.title
        row.content_type = response.content_type
        if row.content_type in DOC_CONTENT_TYPES:
            for (source, text), synthetic in self._incoming[url].items():
                self._record(url, source, text, response, synthetic=synthetic)
            return
        if response.status != 200 or row.content_type != "text/html":
            row.notes = "Unavailable or non-HTML page"
            return
        for decision, target, text in self._links(response):
            if decision == "invalid":
                self.invalid_links += 1
            elif decision == "route":
                self.route_exclusions += 1
            elif decision == "text":
                row.excluded_view_pdf_links += 1
            elif self._discover(target, url, text):
                row.document_links += 1
            else:
                row.outgoing_internal_links += 1

    def _links(self, response):
        for href, label in response.links:
            target = _resolve_url(href, self.config, response.effective_url)
            if not target:
                yield "invalid", None, ""
            elif _excluded_route(target, self.config):
                yield "route", None, ""
            else:
                text = " ".join(label.split())
                yield ("text" if text.casefold() in self._excluded else "link"), target, text

    def run(self):
        self.initialize()
        while self.can_step:
            self.step()
        return self


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--config", required=True)
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    if not args.validate_only:
        parser.error("Live crawling is disabled. Only --validate-only is available.")
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        parser.error(str(exc))
    print(f"Valid configuration for {config.municipality.name}")


if __name__ == "__main__":
    main()
