# Offline checkpoints and recovery

Use [crawler_checkpoint.py](../crawler_checkpoint.py) from Python with the
same validated configuration, input fixtures and explicit execution UUID.
There is no newest-run selection, live transport or resume CLI. The
[configuration CLI](configuration.md) only validates settings.

## Offline example

Run this Python block from the repository root on a supported local POSIX
filesystem. The test harness temporarily redirects the project root before
loading configuration. It leaves the checkout untouched and removes only its
own temporary data. In a persistent run, retain the UUID returned by
`start_execution` and keep the original fixture evidence available.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import crawler_config
from crawler_checkpoint import start_execution, resume_execution, publish_execution
from crawler_publication import verify_inventory
from municipal_crawler import OfflineResponse

example = Path("configs/example.json").resolve()
with TemporaryDirectory() as tmp, patch.object(
    crawler_config, "PROJECT_ROOT", Path(tmp).resolve()
):
    config = crawler_config.load_config(example)
    home, boards = config.start_urls
    pdf = "https://town-a.example/media/7"
    fixtures = {
        home: OfflineResponse(200, "text/html", (("/media/7", "Budget"),)),
        boards: OfflineResponse(200, "text/html", ((pdf, "Download"),)),
        pdf: OfflineResponse(200, "application/pdf"),
    }
    uid = start_execution(config, fixtures)
    partial = resume_execution(config, fixtures, uid, max_steps=1)
    assert partial.pending_pages == (boards,)
    restored = resume_execution(config, fixtures, uid, max_steps=0)
    assert restored.pages == partial.pages
    complete = resume_execution(config, fixtures, uid)
    assert not complete.can_step and len(complete.pages) == 2
    assert complete.documents[pdf].source_page_count == 2
    assert len(complete.checked_docs) == 1
    snapshot = publish_execution(config, fixtures, uid)
    data = verify_inventory(config, expected_snapshot=snapshot)
    assert len(data) == 5 and b"Budget" in data["links.csv"]
    print(data["summary.txt"].decode("utf-8"))
```

## Identities and storage

| Identity | What it identifies |
| --- | --- |
| `config_sha256` | Validated settings, including budgets and relative destination. See the [fingerprint contract](inventory-output.md). |
| `execution_id` | One initialization, selected by canonical lowercase UUIDv4 even if inputs match another run. |
| `input_sha256` | Entire response mapping, including unused evidence. |
| `verified_snapshot_sha256` | A matching published inventory observed at verification time, initially null. |

```text
output/
  .publication.lock
  .checkpoints/<config_sha256>/<execution_id>/
    execution.json
    state.json
    .checkpoint.lock
```

Locks are transient during normal operation. Checkpoints are separate from
the six published files. Never use the internal namespace as a destination.

Each invocation snapshots URL strings mapped to `OfflineResponse` values.
It validates integer status and string metadata (effective URL may be null),
copies list or tuple anchor pairs into ordered tuples of strings and wraps
the copied mapping in a read-only view. Keep inputs stable while copying.
Subsequent caller mutations cannot change this snapshot. Fingerprinting uses
SHA-256 over compact sorted-key ASCII-escaped JSON of the response records.
Mapping insertion order is immaterial. Anchor order affects discovery and
the digest. Changing evidence between calls invalidates resume.

### Version 1 records

`execution.json` is installed exclusively during initialization. Its exact
canonical bytes encode `identity_version` (1), `execution_id`, `config_sha256`,
`input_sha256` and `execution_token` (32 random bytes as 64 lowercase hex
characters). All five fields also occur in state. Ordinary updates leave the
identity file alone and compare it again before replacing state.

`state.json` contains the following additional required fields.

| Fields | Representation |
| --- | --- |
| `checkpoint_version`, `engine_version`, `mode` | Integer 1, integer 1 and `offline`. |
| `sequence` | 1 for the initialized seed batch, plus one per completed page and one if publication evidence is recorded. |
| `status`, `verified_snapshot_sha256` | Execution status and independent publication evidence. |
| `page_attempts`, `document_inspections` | Cumulative counts against the configured limits. |
| `pending_pages`, `incoming` | Ordered page queue and URL-to-ordered-triples mapping of source, label and synthetic flag for page targets, including completed ones. |
| `pages`, `documents` | Ordered arrays of record objects with the corresponding [CSV field names](inventory-output.md), typed counts, evidence, first-seen and fetch timestamps. |
| `sources`, `synthetic` | Document URL to sorted source/label pairs, and sorted document URLs with synthetic seed relationships. |
| `checked`, `direct`, `deferred` | Sorted URL arrays for consumed inspection slots, their direct-response subset and uninspected candidates. |
| `destinations` | Sorted arrays of kind, requested URL, effective URL and resolution status. |
| `route_exclusions`, `invalid_links` | Occurrence counters. Label exclusions reside in page records. |
| `checkpoint_sha256` | SHA-256 of canonical state excluding this field. The stored JSON ends in LF outside the digest. |

Restoration rejects malformed JSON, duplicate keys, incompatible versions,
historical checkpoints and mismatched identities. It builds a temporary graph
from the saved prefix and immutable fixture evidence, checks ordered work,
URL scope, exclusions, relationships, provenance, offset-bearing timestamps,
limits and publication consistency, then compares canonical state. No automatic
migration occurs. A digest alone cannot validate those relationships.

## Work and interruption boundaries

Initialization processes all seeds once, including dedicated document seeds.
One step processes one page and all discoveries and inspections it triggers.
Only the completed unit is saved. A failed in-memory instance should be discarded.
Resume the last valid checkpoint to repeat the interrupted page. An interrupted
seed batch may leave no resumable state. Future live replay would need separate
request safety and pacing rules.

`max_steps` bounds complete pages in this invocation. Zero validates and
restores without advancing. Restoration does not reseed, navigate completed
targets, repeat inspections, regenerate saved timestamps or reset budgets.
Incoming references preserve first-seen ordering if a pending page later returns
a document. Subsequent steps use the current clock. Reproducible comparisons
between independent runs require controlled clocks.

- `in_progress` permits additional page work.
- `queue_exhausted` means no pending page, even if the page limit was reached.
- `page_limit` means the page budget left pending targets.

Both terminal statuses allow publication. Terminal resume returns the inventory
unchanged. Explicit stepping then fails. Document exhaustion defers further
inspections while page processing may continue.

## Failure handling

Use a trusted local filesystem with cooperating writers, descriptor-relative
no-follow operations, exclusive creation, same-directory hard links, atomic
replacement and file and directory synchronization. Unsupported required
operations fail. The execution lock precedes the root publication lock when
both are needed. Separate executions have distinct locks. All publishers share
the root lock. A competing writer fails without waiting.

| Observation | Response |
| --- | --- |
| Missing identity or state, unexpected files, interrupted installation | Preserve the directory for investigation. Do not adopt or repair it. Start a separate execution if needed. |
| Existing lock | Stop. Establish ownership and confirm writers have stopped before manual investigation. Never reclaim a lock by age or automatically. |
| Failure before replacing an existing checkpoint | The earlier state remains installed. Resolve any lock or unexpected-file issue before explicit resume. |
| Directory sync failure after replacement | The newer state may already be installed. Read and validate the available state. Crash durability is uncertain. |
| Partial publication | Preserve evidence. No overwrite, automatic cleanup or repair is provided. |

Initial files use exclusive hard-link installation. Updates synchronize a
same-directory temporary file, recheck preceding state and identity under the
execution lock, use atomic replacement for state only and synchronize the
directory. A process crash can strand a lock or temporary file.

## Publication and reconciliation

Completion alone writes no inventory. `publish_execution` publishes a terminal
run to a fresh destination, verifies its snapshot and five artifact byte strings,
then records the snapshot in state. If publication succeeded but recording
failed, explicitly call `publish_execution(config, fixtures, uid, reconcile=True)`
with the same inputs. This checks an existing inventory and can record a match
without rewriting published files. Equal metrics alone are insufficient.
A recorded hash is historical evidence. Verify current files again before use.

Checksums detect inconsistencies. The separate token blocks an accidental state
copy with a changed UUID and recomputed digest. Someone rewriting both records
or copying the destination token can still forge consistent evidence. There is
no authentication, rollback protection or proof of durability. Keep local files
private.
