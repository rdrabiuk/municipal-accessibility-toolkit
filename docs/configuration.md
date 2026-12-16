# Municipal crawler configuration, version 1

The generalized crawler supports configuration validation from the command
line. Python supports offline discovery, [inventory publication](inventory-output.md)
and [checkpoint resume](checkpoints.md). Live crawling is disabled. Omitting
`--validate-only` exits with code 2. No setting enables network navigation.
The historical script is excluded from this distribution.

From the repository root, validate the [complete fictional example](../configs/example.json)
using the existing environment.

```sh
.venv/bin/python -B municipal_crawler.py --config configs/example.json --validate-only
.venv/bin/python -B -m unittest discover -s tests -v
```

The Python function `load_config()` returns a frozen `CrawlerConfig` with frozen nested records,
tuples, a frozenset of hosts and an absolute output Path. Catch `ConfigError`
(a ValueError) for invalid input. No browser, network or directory creation is
required. Use `configs/*.local.json` for local variants. Never include secrets.

## Minimal example

```json
{
  "schema_version": 1,
  "municipality": {"name": "Town of Birch Hollow"},
  "start_urls": ["https://town-b.example/"],
  "allowed_hosts": ["town-b.example"],
  "crawl": {"max_pages": 10, "max_documents": 20},
  "output": {"directory": "output/town-b"}
}
```

## Contract

Use a UTF-8 JSON object. Field names are case-sensitive. Unknown fields,
duplicate keys and incorrect types fail validation. Strings are trimmed and
must be nonempty when supplied. Boolean values cannot substitute for numbers.

| Required field | Accepted value |
| --- | --- |
| `schema_version` | Integer 1 |
| `municipality.name` | Display name |
| `start_urls` | Nonempty ordered array of absolute HTTPS URLs |
| `allowed_hosts` | Nonempty array of exact ASCII DNS names with at least two labels and an alphabetic final label. Case is folded to lowercase. No IP literals, wildcards, ports or implied subdomains |
| `crawl.max_pages` | Positive integer page attempt limit |
| `crawl.max_documents` | Positive integer document inspection limit |
| `output.directory` | Relative path strictly below the repository's output directory |

The entire `documents` and `exclude` objects may be omitted.

| Optional field | Default | Meaning |
| --- | --- | --- |
| `municipality.state` | Empty string | Jurisdiction label |
| `documents.extensions` | All supported extensions | Array of supported suffixes, normalized to lowercase. An empty array disables suffix selection |
| `documents.path_prefixes` | `[]` | Candidate document routes |
| `documents.media_id_prefix` | `null` | Single route or null. Identifies the next path segment as an optional media ID |
| `exclude.path_prefixes` | `[]` | Excluded routes, including starting URLs |
| `exclude.link_text` | `[]` | Array of anchor labels for exact matching after whitespace normalization and case folding |
| `crawl.delay_seconds` | `1.0` | Finite number at least 0.5, representable as a Python float |

Supported suffixes are `.pdf`, `.doc`, `.docx`, `.xls`, `.xlsx`, `.ppt`, `.pptx`, `.rtf` and `.txt`.

## URL and route rules

Each seed must use an allowed hostname and either no port or explicit port
443. Credentials, embedded whitespace, backslashes, repeated path slashes,
percent escapes in paths and dot segments are rejected. Query strings and
fragments do not participate in route checks. Seed order and spelling are
preserved after trimming.

A prefix is a literal, case-sensitive absolute path with one or more segments.
Segments use ASCII letters, digits, hyphens, underscores, periods and tildes.
Empty segments, standalone `.` or `..`, patterns and the root alone are invalid.
One optional trailing slash is removed. Both `/admin` and `/admin/` match
`/admin`, `/admin/` and `/admin/users`. Neither matches `/administrator` or
`/Admin`. An excluded seed is an error. During offline discovery, route and label
exclusions take precedence over document suffixes and route matches.

## Offline discovery

Supply normalized URL keys and simulated responses. Missing fixtures remain
unresolved. The in-memory run below performs no retries, downloads, pacing or
output writes. Persistence requires explicit Python calls.

```python
from crawler_config import load_config
from municipal_crawler import OfflineCrawler, OfflineResponse

config = load_config("configs/example.json")
fixtures = {
    config.start_urls[0]: OfflineResponse(200, "text/html", (("/media/7", "Budget"),)),
    config.start_urls[1]: OfflineResponse(200, "text/html"),
    "https://town-a.example/media/7": OfflineResponse(200, "application/pdf"),
}
inventory = OfflineCrawler(config, fixtures).run()
assert inventory.documents["https://town-a.example/media/7"].confirmed
```

- `max_pages` counts distinct queued page attempts, including failures and
  pages that unexpectedly return a document.
- `max_documents` counts unique inspection attempts in `checked_docs`, including
  failures. A known candidate gets a dedicated fixture lookup. A document
  encountered during a page attempt reuses that response and consumes one
  inspection slot without another lookup. After the limit, pages can still
  yield document MIME evidence in `pages`. Additional candidates and their
  links remain recorded but unconfirmed.
- Count confirmations from `DocumentRow.confirmed`. Each requires HTTP 200 and
  a recognized document MIME type. This checks neither file bytes nor
  accessibility. A suffix alone only identifies a candidate.

Relative links resolve against the authorized absolute `effective_url` when
provided. Discovery removes fragments and resolves dot segments while retaining
internal repeated slashes, trailing slashes, accepted escape spelling and raw
query order. Unlike seeds, discovered paths can contain ordinary UTF-8 escapes.
Ambiguous encoded separators, percent signs and dot segments are rejected.

### Reporting and provenance

Real anchor sources use normalized requested URLs that join to `pages.csv`.
A synthetic document seed can refer to itself without a page row.
Two requested aliases of one effective page count as two
sources. The companion `provenance.csv` records requested and effective
URLs separately. Reports count actual linked pages separately from synthetic
seed relationships.
The historical `excluded_view_pdf_links` field counts all configured link-text
exclusions, including labels unrelated to PDFs. Route exclusions are separate
and do not increment this field.

## Output paths

The input JSON filename is relative to the caller's working directory unless
absolute. In contrast, `output.directory` always starts with `output/` and is
resolved from the directory containing `crawler_config.py`, regardless of
the working directory or JSON file location. Use forward slashes and a named
subdirectory such as `output/town-b`. Omit the trailing slash.

Absolute paths, colons, backslashes, empty components, dot segments, the
output root itself, symlinks in the path, resolved paths outside the root and
existing file collisions fail validation. Existing directories may validate.
Validation neither reserves a directory nor authorizes overwriting it.
The names
`.publication.lock`, `.publisher.lock`, `.checkpoints`, `.checkpoint.lock` and
components starting with `.publishing-` are reserved at every level below
`output/`, including case variants. Publication rechecks containment, refuses
nesting inside an inventory and requires a fresh empty destination. Checkpoints
use a separate reserved tree. Changing the destination changes configuration
identity and prevents resuming the previous execution with those settings.

## Example validation errors

- `municipality.name is required`
- `start_urls[0] hostname must be in allowed_hosts`
- `crawl.max_pages must be a positive integer`
- `unknown field crawl.delay_second`
- `output.directory escapes the designated output root`

Fix the reported field and reload. Malformed JSON errors include the file
and decoder location. Duplicate key errors identify the repeated key.
