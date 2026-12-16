# Offline inventory output, version 1

Use this contract to interpret a completed fictional run. The generalized crawler
works from supplied responses. It makes no accessibility or compliance assessment.

## Read a published inventory

A fresh publication contains exactly six files. The three historical tables are
`pages.csv`, `documents.csv` and `links.csv`. The companion `provenance.csv`
records destinations. `summary.txt` is UTF-8 text with LF line endings.
`manifest.json` binds the other five artifacts to the configuration and metrics.

**Treat CSV cells as untrusted input.** Canonical evidence retains text such as
titles and labels that a spreadsheet can interpret as formulas. CSV quoting and
the byte order mark do not prevent execution. Use a CSV parser and treat fields
as data. Production spreadsheet delivery requires a separate spreadsheet-safe
export. That export remains outstanding.

Call `verify_inventory(config)` from [crawler_publication.py](../crawler_publication.py).
When a snapshot is known, pass `expected_snapshot` as well. Consume the returned
mapping of five filenames to verified bytes directly. Reopening paths can read
different bytes. The [offline example](checkpoints.md#offline-example) demonstrates
this workflow. Reject failures, extra files and incomplete sets.

## CSV schemas

All CSVs use UTF-8 with BOM (`utf-8-sig`), comma delimiters, double quotes
with embedded quotes doubled, minimal quoting and CRLF record terminators.
Use a CSV reader with newline translation disabled. The headers below omit the BOM.

### pages.csv

```csv
url,title,status,content_type,fetched_at,outgoing_internal_links,document_links,excluded_view_pdf_links,notes
```

One row per attempted normalized requested page URL, including failures and
unexpected document responses. Pending pages have no row. Only HTTP 200
`text/html` produces anchor discoveries. Outgoing and document link counters
count accepted anchor occurrences by classification at discovery time, including
duplicates. A page later returning a document does not retroactively change them.
The historical `excluded_view_pdf_links` counts every configured label exclusion,
even unrelated labels. A route exclusion takes precedence.

### documents.csv

```csv
url,media_id,document_type,status,content_type,filename,content_length,last_modified,first_seen_from,first_seen_link_text,first_seen_at,source_page_count,notes
```

One row per distinct requested candidate URL. A suffix, a configured route or a
recognized document MIME response during page processing can identify a candidate.
Only an inspected HTTP 200 response with a recognized document MIME confirms it.
MIME comparisons use lowercase types without parameters. The
[document type mapping](../municipal_crawler.py) includes PDF, Word, Excel,
PowerPoint, RTF and plain text. No bytes are downloaded or independently checked.

Missing text, optional metadata and absent media IDs use empty cells. Missing
HTTP status uses 0. Unknown document type uses `unknown`. Counts use integers.
Deferred candidates have no document response evidence, even when their page
row has a document MIME. First-seen fields preserve the original discovery,
including its source and label. The default clock writes ISO timestamps in UTC.

### links.csv

```csv
document_url,document_type,media_id,source_page_url,source_page_title,source_category,link_text
```

One row per distinct (document URL, requested source URL, normalized label).
Repeated whitespace collapses. Distinct labels on the same source produce multiple
rows but contribute only one to that document's `source_page_count`.
Category uses the lowercased first path segment or `home` for the root.
A source without a page row has an empty title.

A seed that becomes a document contributes a synthetic self-reference with
`[direct]` as its label. It counts toward source counts, pairs and relationships.
Actual linked pages exclude synthetic references. A real anchor can also say
`[direct]`. Check the source and document identities before classifying it.

### provenance.csv

```csv
resource_kind,requested_url,effective_url,status,content_type,resolution_status
```

Join on kind (`document` or `page`) and requested URL. A URL may occur in both
roles. Relative links use the accepted effective page URL as their base. Requested
aliases remain separate, even when they resolve to a common destination.

- `unchanged` and `changed` compare known normalized URLs. No redirect chain is inferred.
- `rejected` means the supplied destination failed validation.
- `unavailable` covers missing responses, absent status or deferred inspection.

Rejected and unavailable destinations have empty effective URLs. Invalid destination
metadata is discarded.

## Reporting and reconciliation of counts

The manifest uses these exact [metric names](../crawler_output.py). Counts refer
to one execution. Page and document roles overlap, so adding both counts can
double-count targets.

| Accounting rule | Interpretation |
| --- | --- |
| `discovered = attempted + pending` | Unique page targets split into attempted and queued work. Dedicated document seeds bypass the page queue. |
| `attempted = html + direct_responses + other_pages` | Successful HTML, recognized document MIME at any status, and all other outcomes. |
| `candidates = inspected + deferred` | Unique document targets split by whether they received an inspection slot. |
| `inspected = dedicated + direct_inspections` | Dedicated lookups plus reused page evidence. Failed inspections consume a slot too. |
| `direct_inspections <= direct_responses` | A direct response can arrive after inspection slots run out. |
| `inspected = confirmed + inspected_unresolved` | Confirmed documents include the `confirmed_pdfs` subset. |
| `unresolved = inspected_unresolved + deferred` | Every candidate lacking confirmation, including deferred work. |
| `effective_linked_pages <= linked_pages <= html` | Distinct known effective destinations versus requested HTML sources with real document relationships. |
| `synthetic <= candidates <= pairs <= relationships` | Synthetic self-references, documents, distinct document/source pairs and distinct triples including labels. |
| `route_exclusions`, `text_exclusions`, `invalid_links` | Counts of discarded anchor occurrences. Invalid or unauthorized links are filtered first, then routes, then normalized labels. |

`queue_exhausted` means zero pending pages. `page_limit_reached` and
`document_limit_reached` mean exact equality with the configured budgets.
A limit can coincide with finishing all available work. At termination, positive
`pending` identifies blocked page work and positive `deferred` identifies blocked
inspections. Neither exhaustion nor successful publication establishes complete
municipal coverage.

### Fictional example

In the [golden inventory](../tests/fixtures/golden/summary.txt), the requested
Town A home page resolves to `https://town-a.example/boards/`.
[Budget and Download](../tests/fixtures/golden/links.csv) point to the same
seeded PDF at `/media/7`. Its synthetic source brings its source count to two.
Minutes points to `/media/8`, which returned 404. The result is two candidates,
one confirmed PDF, one unresolved candidate, one actual linked page, three pairs
and four relationships. Both inspections were dedicated.

## Determinism, manifest and publication

`serialize_inventory(run)` produces five in-memory byte strings. Pages and
documents sort by requested URL. Links sort by document, source and text.
Provenance lists documents before pages, each sorted by requested URL.
Identical ordered evidence and clock values give reproducible bytes. Real clock
differences affect output and snapshot identity.

The manifest is compact sorted-key JSON with a trailing LF. Its fields are
`manifest_version` and `output_format_version` (both 1), `execution_mode`
(`offline`), `config_sha256`, `metrics`, `artifacts` and `snapshot_sha256`.
Each artifact entry includes byte `size` and `sha256`. CSVs also include
`records` excluding the header. The snapshot hashes the canonical manifest
before adding the snapshot field, without the trailing LF. Canonical manifest
JSON uses ASCII escaping and no separator spaces.

`config_fingerprint()` hashes validated settings including defaults, sorted
hosts and the output path relative to the output root, independent of checkout
location. It uses compact sorted-key UTF-8 JSON with non-ASCII text preserved.
Different executions can produce the same snapshot.

`publish_inventory(run)` requires a terminal run and a fresh empty destination.
The publisher holds the root lock during destination creation and installation.
Each synchronized temporary file is installed by a same-directory hard link
that refuses existing names. The manifest is installed last. Readers check
the exact file set, reconstruct the manifest from bytes and reported metrics,
check row consistency and summary text, then recheck membership and manifest.
They do not take the writer lock.

Individual installs are atomic. A crash can leave a partial directory. Preserve
it for investigation. There is no overwrite or repair mode. Verification cannot
prove publisher identity, crash durability or reconstruct unlogged pending work
and discarded anchors. See [recovery](checkpoints.md) for filesystem assumptions.

Historical consumers must tolerate added files, deterministic ordering,
corrected counting, broader exclusion semantics, unresolved records and
synthetic references. The human summary has its own wording. Verify downstream
imports before production use. Historical schema continuity alone cannot
establish consumer compatibility.
