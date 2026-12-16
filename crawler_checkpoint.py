"""Explicit offline checkpoints. No live navigation or automatic recovery.

start_execution persists the initialized frontier and returns a UUID. Use
resume_execution with that UUID and the same fixtures. max_steps bounds this
invocation only. A failed page is discarded and may be retried from the last
stable boundary. Future live requests would need a separate replay policy.

The exclusive execution.json binds state to a particular initialization.
This detects accidental substitution, including a rehashed UUID change. It
cannot authenticate evidence against someone rewriting both files or copying
the destination token. Incomplete initialization requires manual investigation.

Keep the execution lock before taking publication's root lock. Never reclaim
abandoned locks by age. A verified snapshot records matching bytes only, not
publisher authenticity, ownership of those bytes, or crash durability.
"""

import hashlib
import json
import os
import secrets
import uuid
from contextlib import ExitStack, contextmanager
from dataclasses import asdict
from datetime import datetime

import crawler_publication as publication
from crawler_config import config_fingerprint
from crawler_output import metrics, serialize_inventory
from municipal_crawler import (DOC_CONTENT_TYPES, DocumentRow, OfflineCrawler, PageRow,
                               _now, is_candidate, media_id, normalize_url)

IDENTITY = "execution.json"
STATE = "state.json"
LOCK = ".checkpoint.lock"


class CheckpointError(ValueError):
    """Checkpoint ownership, compatibility or evidence check failed."""


def _digest(value):
    return hashlib.sha256(publication._canonical(value)).hexdigest()


def input_fingerprint(responses):
    """Mapping insertion order is immaterial. Anchor order affects discovery."""
    return _digest({url: asdict(response) for url, response in responses.items()})


def _uuid(value):
    try:
        valid = isinstance(value, str) and str(uuid.UUID(value, version=4)) == value
    except ValueError:
        valid = False
    if not valid:
        raise CheckpointError("Expected a canonical execution UUIDv4")
    return value


@contextmanager
def _owned(config, execution_id, *, create=False):
    publication._parts(config)
    _uuid(execution_id)
    if os.rename not in os.supports_dir_fd:
        raise CheckpointError("Directory-relative checkpoint replacement unsupported")
    with publication._output_root(create=create) as root, ExitStack() as stack:
        fd = root
        for name in (".checkpoints", config_fingerprint(config)):
            fd = publication._open_child(fd, name, create)
            stack.callback(os.close, fd)
        if create:
            # A UUID collision must never adopt another execution.
            os.mkdir(execution_id, 0o700, dir_fd=fd)
            publication._sync_directory(fd)
        fd = publication._open_child(fd, execution_id, False)
        stack.callback(os.close, fd)
        with publication._writer(fd, LOCK, CheckpointError):
            expected = {LOCK} if create else {LOCK, STATE, IDENTITY}
            if set(os.listdir(fd)) != expected:
                raise CheckpointError("Missing state or unexpected execution files")
            yield fd


def _identity(fd, run, execution_id, *, create=False):
    identity = {"identity_version": 1, "execution_id": execution_id,
                "config_sha256": config_fingerprint(run.config),
                "input_sha256": input_fingerprint(run._responses)}
    if create:
        identity["execution_token"] = secrets.token_hex(32)
        publication._atomic_write(fd, IDENTITY, publication._canonical(identity))
    else:
        raw = publication._read(fd, IDENTITY)
        try:
            token = json.loads(raw.decode("utf-8"), object_pairs_hook=publication._unique)["execution_token"]
            if type(token) is not str or len(token) != 64 or any(c not in "0123456789abcdef" for c in token):
                raise ValueError
        except (ValueError, TypeError, KeyError, RecursionError) as exc:
            raise CheckpointError("Malformed execution identity") from exc
        identity["execution_token"] = token
        if raw != publication._canonical(identity):
            raise CheckpointError("Execution identity mismatch")
    return identity


def _check_identity(fd, identity):
    if publication._read(fd, IDENTITY) != publication._canonical(identity):
        raise CheckpointError("Execution identity changed under lock")


def _status(run):
    if run.can_step:
        return "in_progress"
    return "page_limit" if run.pending_pages else "queue_exhausted"


def _payload(run, identity, published=None):
    # Every seed batch and completed page commits once. Publication adds one.
    return {
        "checkpoint_version": 1, "engine_version": 1, "mode": "offline",
        **identity, "sequence": 1 + len(run.pages) + int(published is not None),
        "status": _status(run), "verified_snapshot_sha256": published,
        "page_attempts": len(run.pages), "document_inspections": len(run.checked_docs),
        "pending_pages": list(run.pending_pages),
        "incoming": {u: [[source, text, seed] for (source, text), seed in refs.items()]
                     for u, refs in run._incoming.items()},
        "pages": [asdict(row) for row in run.pages.values()],
        "documents": [asdict(row) for row in run.documents.values()],
        "sources": {u: sorted(refs) for u, refs in run.doc_sources.items()},
        "checked": sorted(run.checked_docs), "direct": sorted(run.direct_inspections),
        "deferred": sorted(run.deferred_docs), "synthetic": sorted(run.synthetic_sources),
        "destinations": [[kind, u, *value] for (kind, u), value in sorted(run.destinations.items())],
        "route_exclusions": run.route_exclusions, "invalid_links": run.invalid_links,
    }


def _encode(payload):
    return publication._canonical({**payload, "checkpoint_sha256": _digest(payload)}) + b"\n"


def _save(fd, identity, payload, previous=None):
    data = _encode(payload)
    if previous is None:
        _check_identity(fd, identity)
        publication._atomic_write(fd, STATE, data)
    else:
        temp = ".state-" + secrets.token_hex(16)
        out = os.open(temp, os.O_CREAT | os.O_WRONLY | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        try:
            with os.fdopen(out, "wb") as stream:
                if stream.write(data) != len(data):
                    raise OSError("Incomplete checkpoint write")
                stream.flush()
                os.fsync(stream.fileno())
            if publication._read(fd, STATE) != previous:
                raise CheckpointError("Execution changed under lock. Refusing replacement")
            _check_identity(fd, identity)
            os.replace(temp, STATE, src_dir_fd=fd, dst_dir_fd=fd)
        except BaseException:
            os.unlink(temp, dir_fd=fd)
            raise
        try:
            publication._sync_directory(fd)
        except (OSError, publication.PublicationError) as exc:
            exc.add_note("Checkpoint replaced. Crash durability unverified.")
            raise
    return data


def _timestamp(value):
    try:
        if datetime.fromisoformat(value).tzinfo is None:
            raise ValueError
    except (TypeError, ValueError) as exc:
        raise CheckpointError("Expected timestamp with UTC offset") from exc
    return value


def _restore_graph(run, state):
    """Validate the stored prefix against the supplied offline evidence.

    Build a temporary ordered graph. No initialization, navigation, inspection,
    clock calls or persistence occur here. Only matching evidence is accepted.
    """
    incoming = run._incoming
    sources = {}

    def edge(url, source, text, seed=False):
        if url is None:
            raise CheckpointError("Invalid seed")
        if is_candidate(url, run.config) or url in sources:
            sources.setdefault(url, {})[source, text] = seed
        else:
            if url not in incoming:
                run._queue.append(url)
            incoming[url][source, text] = seed

    for seed in run.config.start_urls:
        url = normalize_url(seed, run.config)
        edge(url, url, "[direct]", True)

    for saved in state["pages"]:
        if not run.can_step or saved["url"] != run._queue[0]:
            raise CheckpointError("Invalid page order or budget")
        url = run._queue.popleft()
        row = run.pages[url] = PageRow(url, fetched_at=_timestamp(saved["fetched_at"]))
        response = run._fixture_response(url)
        run._destination("page", url, response)
        if response is None:
            row.notes = "Missing fixture or invalid effective URL"
            continue
        row.status, row.content_type, row.title = response.status, response.content_type, response.title
        if row.content_type in DOC_CONTENT_TYPES:
            sources[url] = incoming[url].copy()
        elif row.status == 200 and row.content_type == "text/html":
            for decision, target, label in run._links(response):
                if decision == "link":
                    edge(target, url, label)
                    if target in sources:
                        row.document_links += 1
                    else:
                        row.outgoing_internal_links += 1
                elif decision == "route":
                    run.route_exclusions += 1
                elif decision == "text":
                    row.excluded_view_pdf_links += 1
                else:
                    run.invalid_links += 1
        else:
            row.notes = "Unavailable or non-HTML page"

    for (url, refs), saved in zip(sources.items(), state["documents"], strict=True):
        first, text = next(iter(refs))
        doc = run.documents[url] = DocumentRow(
            url, media_id(url, run.config.documents.media_id_prefix),
            first_seen_from=first, first_seen_link_text=text,
            first_seen_at=_timestamp(saved["first_seen_at"]),
            source_page_count=len({source for source, _ in refs}))
        run.doc_sources[url] = set(refs)
        if any(refs.values()):
            run.synthetic_sources.add(url)
        if len(run.checked_docs) == run.config.crawl.max_documents:
            run.deferred_docs.add(url)
            run.destinations["document", url] = ("", "unavailable")
            doc.notes = "Document inspection limit reached"
        else:
            run.checked_docs.add(url)
            if url in run.pages:
                run.direct_inspections.add(url)
            run._document_evidence(doc, run._fixture_response(url))
    metrics(run)


def _load(fd, run, identity):
    raw = publication._read(fd, STATE)
    try:
        state = json.loads(raw.decode("utf-8"), object_pairs_hook=publication._unique)
        if not isinstance(state, dict) or "checkpoint_version" not in state:
            raise CheckpointError("Unsupported historical or unversioned checkpoint")
        if state.pop("checkpoint_sha256") != _digest(state):
            raise CheckpointError("Checkpoint digest mismatch")
        if state["checkpoint_version"] != 1 or state["engine_version"] != 1:
            raise CheckpointError("Unsupported checkpoint or engine version")
        if any(state.get(key) != value for key, value in identity.items()):
            raise CheckpointError("Execution, configuration or fixture identity mismatch")
        _restore_graph(run, state)
        published = state["verified_snapshot_sha256"]
        if published is not None:
            if run.can_step or published != _snapshot(run):
                raise CheckpointError("Inconsistent publication evidence")
        # Exact canonical comparison also rejects bool/int substitutions, missing
        # or extra fields, out-of-scope URLs, duplicate work and altered links.
        if publication._canonical(state) != publication._canonical(
                _payload(run, identity, published)):
            raise CheckpointError("Checkpoint disagrees with validated execution evidence")
    except CheckpointError:
        raise
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError) as exc:
        raise CheckpointError("Malformed checkpoint") from exc
    _check_identity(fd, identity)
    run._initialized = True
    return raw, published


def start_execution(config, responses, *, clock=_now):
    """Persist the initial seed batch. Save the returned UUID for explicit resume."""
    execution_id = str(uuid.uuid4())
    run = OfflineCrawler(config, responses, clock=lambda: _timestamp(clock()))
    run.initialize()
    with _owned(config, execution_id, create=True) as fd:
        identity = _identity(fd, run, execution_id, create=True)
        _save(fd, identity, _payload(run, identity))
    return execution_id


def resume_execution(config, responses, execution_id, *, max_steps=None, clock=_now):
    """Commit each complete page. Terminal resumes return the unchanged inventory."""
    if max_steps is not None and (type(max_steps) is not int or max_steps < 0):
        raise CheckpointError("max_steps must be a nonnegative integer")
    run = OfflineCrawler(config, responses, clock=lambda: _timestamp(clock()))
    with _owned(config, execution_id) as fd:
        identity = _identity(fd, run, execution_id)
        previous, _ = _load(fd, run, identity)
        steps = 0
        while run.can_step and (max_steps is None or steps < max_steps):
            run.step()
            previous = _save(fd, identity, _payload(run, identity), previous)
            steps += 1
    return run


def _snapshot(run):
    return publication._manifest(run.config, serialize_inventory(run), metrics(run))["snapshot_sha256"]


def publish_execution(config, responses, execution_id, *, reconcile=False):
    """Explicitly publish a terminal run or reconcile a matching existing inventory.

    If interrupted after publication, request reconcile=True. This mode never
    writes published artifacts. No inventory is overwritten or repaired.
    """
    run = OfflineCrawler(config, responses)
    with _owned(config, execution_id) as fd:
        identity = _identity(fd, run, execution_id)
        previous, recorded = _load(fd, run, identity)
        if run.can_step:
            raise CheckpointError("Cannot publish an in-progress execution")
        if not reconcile:
            if recorded is not None:
                raise CheckpointError("Publication already recorded")
            publication.publish_inventory(run)
        snapshot = _snapshot(run)
        if publication.verify_inventory(config, expected_snapshot=snapshot) != serialize_inventory(run):
            raise CheckpointError("Published inventory differs from execution")
        if recorded is None:
            _save(fd, identity, _payload(run, identity, snapshot), previous)
    return snapshot
