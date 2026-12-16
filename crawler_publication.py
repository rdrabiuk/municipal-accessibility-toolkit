"""Fresh offline publication on local POSIX filesystems, for cooperating writers.

Use publish_inventory(run) and consume only verify_inventory(config)'s returned
bytes. A root lock or incomplete inventory requires manual investigation. Never infer
abandonment from age. Confirm writers have stopped, preserve the directory and
resolve lock ownership manually before using a fresh empty destination.
There is no overwrite or recovery mode. Readers do not acquire the root lock.
After a sync error an installed manifest may still verify logically. This does
not prove crash durability. No failed operation rolls back installed names.

Directory descriptors and no-follow opens reduce path races. A hostile user
able to move directories, replace locks or rewrite the manifest is outside the
trust model. Checksums detect inconsistency, not forgery. Atomicity is per file.
"""

import csv
import errno
import hashlib
import json
import os
import secrets
import stat
from contextlib import ExitStack, contextmanager
from dataclasses import asdict
from io import StringIO

import crawler_config
from crawler_config import CrawlerConfig, config_fingerprint
from crawler_output import (DOCUMENT_FIELDS, LINK_FIELDS, PAGE_FIELDS, PROVENANCE_FIELDS,
                            Metrics, format_summary, metrics, serialize_inventory)
from municipal_crawler import DOC_CONTENT_TYPES, OfflineCrawler

HEADERS = {"pages.csv": PAGE_FIELDS, "documents.csv": DOCUMENT_FIELDS,
           "links.csv": LINK_FIELDS, "provenance.csv": PROVENANCE_FIELDS}
ARTIFACTS = (*HEADERS, "summary.txt")
MANIFEST = "manifest.json"
LOCK = crawler_config.PUBLICATION_LOCK
SUPPORTED = (os.name == "posix" and os.listdir in os.supports_fd
             and {os.mkdir, os.open, os.link, os.stat, os.unlink} <= os.supports_dir_fd
             and {os.link, os.stat} <= os.supports_follow_symlinks)


class PublicationError(ValueError):
    """The destination or inventory evidence is unsuitable for use."""


def _sync_directory(fd):
    try:
        os.fsync(fd)
    except OSError as exc:
        if exc.errno in (errno.EINVAL, errno.ENOTSUP):
            raise PublicationError("Directory synchronization unsupported. Durability unverified.") from exc
        raise


def _parts(config):
    root = crawler_config.PROJECT_ROOT
    path = config.output.directory
    if not path.is_relative_to(root / "output"):
        raise PublicationError("Outside output root")
    parts = path.relative_to(root).parts
    if len(parts) < 2 or ".." in parts:
        raise PublicationError("Expected a subdirectory of output/")
    if any(crawler_config.reserved_output_part(p) for p in parts[1:]):
        raise PublicationError("Reserved output component")
    return parts[1:]


def _open_child(parent, name, create):
    if create:
        try:
            os.mkdir(name, 0o700, dir_fd=parent)
        except FileExistsError:
            pass
        else:
            _sync_directory(parent)
    return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)


@contextmanager
def _writer(root, name=LOCK, error=PublicationError):
    """One exclusive reservation per directory and lock name."""
    try:
        lock = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                       0o600, dir_fd=root)
    except FileExistsError as exc:
        raise error("Writer lock exists. Check for active or abandoned work.") from exc
    try:
        yield
    finally:
        try:
            current = os.stat(name, dir_fd=root, follow_symlinks=False)
            if not os.path.samestat(current, os.fstat(lock)):
                raise error("Writer lock changed. Foreign lock preserved.")
            os.unlink(name, dir_fd=root)
            _sync_directory(root)
        finally:
            os.close(lock)


@contextmanager
def _output_root(*, create):
    if not SUPPORTED or not all(hasattr(os, key) for key in
                                     ("O_NOFOLLOW", "O_DIRECTORY", "O_NONBLOCK")):
        raise PublicationError("Publication requires POSIX no-follow directory operations")
    with ExitStack() as stack:
        project = os.open(crawler_config.PROJECT_ROOT, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        stack.callback(os.close, project)
        root = _open_child(project, "output", create)
        stack.callback(os.close, root)
        yield root


@contextmanager
def _directory(config, *, create):
    """Readers use the same anchored traversal but never acquire the writer lock."""
    parts = _parts(config)
    with _output_root(create=create) as root, ExitStack() as stack:
        if create:
            stack.enter_context(_writer(root))
        fd = root
        for part in parts:
            if create and fd != root:
                entries = set(os.listdir(fd))
                if entries.intersection((*ARTIFACTS, ".publisher.lock", MANIFEST)) or any(
                        crawler_config.reserved_output_part(entry) for entry in entries):
                    raise PublicationError("Cannot nest a new run in an inventory")
            fd = _open_child(fd, part, create)
            stack.callback(os.close, fd)
        if create:
            entries = set(os.listdir(fd))
            if entries.intersection((LOCK, ".publisher.lock")):
                raise PublicationError("Existing destination lock preserved")
            if entries:
                raise PublicationError("Fresh publication requires an empty directory")
        yield fd


def _atomic_write(fd, name, data):
    """Install one synced file atomically without ever replacing an existing name."""
    temp = ".publishing-" + secrets.token_hex(16)
    out = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                  0o600, dir_fd=fd)
    try:
        with os.fdopen(out, "wb") as stream:
            if stream.write(data) != len(data):
                raise OSError("Incomplete inventory write")
            stream.flush()
            os.fsync(stream.fileno())
        # link(2) commits a complete file or fails if a target appeared meanwhile.
        try:
            os.link(temp, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        except OSError as exc:
            if exc.errno in (errno.ENOTSUP, errno.ENOSYS, errno.EXDEV, errno.EPERM):
                raise PublicationError("Atomic publication requires same-directory hard links") from exc
            raise
    finally:
        os.unlink(temp, dir_fd=fd)
    try:
        _sync_directory(fd)
    except OSError as exc:
        exc.add_note(f"{name} installed but directory sync failed. Durability is unverified.")
        raise


def _read(fd, name):
    mode = os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode
    if stat.S_ISLNK(mode):
        raise OSError(errno.ELOOP, "Inventory symlinks are forbidden", name)
    if not stat.S_ISREG(mode):
        raise PublicationError(f"Expected regular file: {name}")
    file_fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(file_fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise PublicationError(f"Expected regular file: {name}")
        return stream.read()


def _metadata(name, data, tables):
    entry = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    if name in HEADERS:
        reader = csv.reader(StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
        fields = HEADERS[name]
        if not data.startswith(b"\xef\xbb\xbf") or next(reader, None) != list(fields):
            raise PublicationError(f"Invalid CSV header: {name}")
        rows = tables[name] = []
        for row in reader:
            if len(row) != len(fields):
                raise PublicationError(f"Malformed row: {name}")
            rows.append(dict(zip(fields, row)))
        entry["records"] = len(rows)
    return entry


def _check_evidence(tables, report):
    """Reconcile published rows. Pending work and discarded anchors have no row log."""
    pages = {r["url"]: r for r in tables["pages.csv"]}
    docs = {r["url"]: r for r in tables["documents.csv"]}
    html = {u for u, r in pages.items() if r["status"] == "200" and r["content_type"] == "text/html"}
    direct = {u for u, r in pages.items() if r["content_type"] in DOC_CONTENT_TYPES}
    deferred = {u for u, r in docs.items() if r["notes"] == "Document inspection limit reached"}
    confirmed = set()
    for url, row in docs.items():
        kind = DOC_CONTENT_TYPES.get(row["content_type"]) if row["status"] == "200" else None
        if row["document_type"] != (kind or "unknown"):
            raise PublicationError("Document type disagrees with HTTP/MIME evidence")
        if kind:
            confirmed.add(url)
        if url in deferred and (row["status"] != "0" or row["content_type"]):
            raise PublicationError("Deferred document has inspection evidence")
        if url in direct and url not in deferred and any(row[k] != pages[url][k] for k in ("status", "content_type")):
            raise PublicationError("Direct response evidence disagrees")

    destinations = {}
    for row in tables["provenance.csv"]:
        key = kind, url = row["resource_kind"], row["requested_url"]
        record = {"page": pages, "document": docs}.get(kind, {}).get(url)
        if (not record or key in destinations
                or any(row[k] != record[k] for k in ("status", "content_type"))):
            raise PublicationError("Inconsistent provenance")
        final = destinations[key] = row["effective_url"]
        expected = {"unchanged" if final == url else "changed"} if final else {"unavailable", "rejected"}
        if row["resolution_status"] not in expected or bool(final) != (row["status"] != "0"):
            raise PublicationError("Inconsistent destination status")

    sources = {u: set() for u in docs}
    links, linked, synthetic = set(), set(), set()
    for row in tables["links.csv"]:
        doc, source, text = row["document_url"], row["source_page_url"], row["link_text"]
        if doc not in docs or row["document_type"] != docs[doc]["document_type"]:
            raise PublicationError("Inconsistent link evidence")
        sources[doc].add(source)
        links.add((doc, source, text))
        if doc == source and text == "[direct]" and source not in html:
            synthetic.add(doc)
        elif source in html:
            linked.add(source)
        else:
            raise PublicationError("Invalid linked source")
    for url, row in docs.items():
        if (row["source_page_count"] != str(len(sources[url]))
                or (url, row["first_seen_from"], row["first_seen_link_text"]) not in links):
            raise PublicationError("Inconsistent document sources")

    exclusions = [int(row["excluded_view_pdf_links"]) for row in pages.values()]
    if (len(pages) != report.attempted or len(docs) != report.candidates
            or len(html) != report.html or not direct <= docs.keys()
            or len(direct) != report.direct_responses or len(direct - deferred) != report.direct_inspections
            or len(deferred) != report.deferred or len(confirmed) != report.confirmed
            or sum(docs[u]["content_type"] == "application/pdf" for u in confirmed) != report.confirmed_pdfs
            or len(links) != report.relationships or len(synthetic) != report.synthetic
            or sum(map(len, sources.values())) != report.pairs or len(linked) != report.linked_pages
            or len({destinations["page", u] for u in linked}) != report.effective_linked_pages
            or any(n < 0 for n in exclusions) or sum(exclusions) != report.text_exclusions):
        raise PublicationError("Inventory metrics disagree with CSV evidence")


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _manifest(config, data, report):
    if set(data) != set(ARTIFACTS):
        raise PublicationError("Unexpected inventory artifact set")
    limits = config.crawl
    if (report.attempted > limits.max_pages or report.inspected > limits.max_documents
            or report.queue_exhausted != (report.pending == 0)
            or report.page_limit_reached != (report.attempted == limits.max_pages)
            or report.document_limit_reached != (report.inspected == limits.max_documents)
            or (report.pending and not report.page_limit_reached)
            or (report.deferred and not report.document_limit_reached)):
        raise PublicationError("Inconsistent execution status")
    if (report.discovered != report.attempted + report.pending
            or report.attempted != report.html + report.direct_responses + report.other_pages
            or report.candidates != report.inspected + report.deferred
            or report.inspected != report.dedicated + report.direct_inspections
            or report.inspected != report.confirmed + report.inspected_unresolved
            or report.unresolved != report.inspected_unresolved + report.deferred
            or report.confirmed_pdfs > report.confirmed
            or report.direct_inspections > report.direct_responses
            or not report.effective_linked_pages <= report.linked_pages <= report.html
            or not report.synthetic <= report.candidates <= report.pairs <= report.relationships):
        raise PublicationError("Inconsistent inventory totals")
    tables = {}
    entries = {name: _metadata(name, data[name], tables) for name in ARTIFACTS}
    counts = (report.attempted, report.candidates, report.relationships,
              report.attempted + report.candidates)
    if tuple(entries[name]["records"] for name in HEADERS) != counts:
        raise PublicationError("Inventory counts disagree with the CSVs")
    _check_evidence(tables, report)
    if data["summary.txt"] != format_summary(config.municipality.name, report).encode():
        raise PublicationError("Summary disagrees with execution evidence")
    result = {
        "manifest_version": 1, "output_format_version": 1,
        "config_sha256": config_fingerprint(config),
        "execution_mode": "offline", "metrics": asdict(report), "artifacts": entries,
    }
    result["snapshot_sha256"] = hashlib.sha256(_canonical(result)).hexdigest()
    return result


def publish_inventory(run: OfflineCrawler) -> dict:
    """Publish a stable completed or budget-stopped offline run to a fresh directory."""
    _parts(run.config)
    if not run.pages and not run.documents:
        raise PublicationError("Run the offline crawler before publishing")
    data = serialize_inventory(run)
    manifest = _manifest(run.config, data, metrics(run))
    with _directory(run.config, create=True) as fd:
        for name in ARTIFACTS:
            _atomic_write(fd, name, data[name])
        _atomic_write(fd, MANIFEST, _canonical(manifest) + b"\n")
    return manifest


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise PublicationError("Duplicate manifest field")
    return result


def verify_inventory(config: CrawlerConfig, *, expected_snapshot: str | None = None) -> dict[str, bytes]:
    """Return the exact verified bytes. Never open filenames supplied by JSON."""
    with _directory(config, create=False) as fd:
        expected = {*ARTIFACTS, MANIFEST}
        if set(os.listdir(fd)) != expected:
            raise PublicationError("Incomplete, busy or unexpected inventory directory")
        raw = _read(fd, MANIFEST)
        try:
            manifest = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
            report = Metrics(**manifest["metrics"])
            for key, value in asdict(report).items():
                flag = key in ("queue_exhausted", "page_limit_reached", "document_limit_reached")
                if type(value) is not (bool if flag else int) or value < 0:
                    raise PublicationError("Invalid metric")
            data = {name: _read(fd, name) for name in ARTIFACTS}
            if _canonical(manifest) != _canonical(_manifest(config, data, report)):
                raise PublicationError("Manifest does not match inventory or configuration")
        except PublicationError:
            raise
        except (KeyError, ValueError, TypeError, csv.Error, RecursionError) as exc:
            raise PublicationError("Invalid inventory or manifest") from exc
        if set(os.listdir(fd)) != expected or _read(fd, MANIFEST) != raw:
            raise PublicationError("Inventory changed during verification")
        if expected_snapshot is not None and manifest["snapshot_sha256"] != expected_snapshot:
            raise PublicationError("Unexpected publication snapshot")
        return data
