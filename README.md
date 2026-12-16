# Municipal Accessibility Toolkit

[![Offline verification](https://github.com/rdrabiuk/municipal-accessibility-toolkit/actions/workflows/offline.yml/badge.svg?branch=main)](https://github.com/rdrabiuk/municipal-accessibility-toolkit/actions/workflows/offline.yml)

Open-source Python software for municipal document inventory and digital accessibility remediation planning.

When a town replaces a form, **which pages still point to the old copy?**
A file count cannot answer that question. The Municipal Accessibility Toolkit
connects each potential document to the pages and link text that lead to it.
Municipal staff can use that information to plan document reviews, investigate
broken links and coordinate updates across departments.

Robert A. Drabiuk leads this independent civic technology initiative.
The [MIT License](LICENSE) allows municipalities, developers, nonprofits and
commercial organizations to use, adapt and share the toolkit.

> This project is independent of municipal government. It is not official
> municipal software. No municipal or organizational endorsement is claimed.

## Current project status

**Offline only.** The application processes supplied responses without contacting
websites. Live crawling is disabled and no live operational use is authorized.
The toolkit does not inspect file contents, assess accessibility or determine
legal compliance.

- **209 automated tests passed** on [three verified environments](docs/installation.md#compatibility).
  Local macOS on Apple Silicon and GitHub-hosted Linux x86-64 ran Python
  3.13.18. GitHub-hosted macOS arm64 ran Python 3.13.17.
- **No third-party Python runtime dependencies.** The offline application and
  demo use the standard library.
- **Configuration-driven discovery.** JSON settings define which hosts, routes
  and document types to include in the offline inventory.
- **Deterministic reporting.** Identical ordered evidence and timestamps produce
  identical CSV and summary files.
- **Checkpoint recovery.** Resume an interrupted run with its saved work,
  source relationships and remaining processing limits.
- **Verified inventory publication.** Each run can write a fresh local inventory
  and verify the files against a manifest of counts and hashes.
- **Runnable fictional demonstration.** [Try the demo](docs/offline-demo.md)
  to trace a shared budget PDF and investigate a missing set of meeting minutes.

## Quick start

Use a fresh checkout on a [verified environment](docs/installation.md).
From the repository root in a POSIX shell with Python 3.13 available, run
the following commands. Skip environment creation if already set up.

```sh
python3.13 -m venv --without-pip .venv
. .venv/bin/activate
python municipal_crawler.py --config configs/example.json --validate-only
python examples/offline_demo.py
```

No package installation, browser, account or network connection is needed
after obtaining the checkout and Python. The crawler CLI only validates
configuration. The separate [demo](docs/offline-demo.md) runs the application.

## Reading the demo results

The fictional Town of Alder Brook demo saves and restores progress, then
verifies a fresh inventory under `output/demo-<UUID>/`. Here are the results
from one run.

| Inventory measure | Count |
| --- | ---: |
| HTML pages processed | 2 |
| Unique document candidates | 2 |
| Confirmed PDF responses | 1 |
| Unresolved candidates | 1 |
| Document-source relationships | 3 |

| Page | Label | Target path |
| --- | --- | --- |
| Home | Budget | `/media/7` |
| Boards | Town budget | `/media/7` |
| Boards | Minutes | `/minutes.pdf` |

Home and Boards use different labels for the same budget. Keeping both links
helps content owners coordinate a replacement and check both pages afterward.
The budget returned HTTP 200 with a PDF media type. The meeting minutes
returned HTTP 404 and remain unresolved despite the `.pdf` extension.
Confirmation uses HTTP status and media type only.

| Question | File to inspect |
| --- | --- |
| What was found and what remains unresolved? | `summary.txt` |
| Which pages were attempted? | `pages.csv` |
| What response evidence exists for each candidate? | `documents.csv` |
| Which pages and labels point to each document? | `links.csv` |
| Where did each requested URL resolve? | `provenance.csv` |
| Which file hashes and counts were verified? | `manifest.json` |

Use a text editor for raw CSV evidence. Spreadsheet software can interpret
untrusted labels as formulas. Keep generated output private.

## Historical case study: Huntington, Massachusetts

In September 2026, the inventory question was which documents residents could
reach from public municipal pages and where those documents were linked.
An independently developed browser prototype identified **1,268 unique
document candidate URLs** and **3,587 distinct relationships** between
documents, source pages and link text.

| Metric | Historical result |
| --- | ---: |
| Attempted crawl targets | 7,490 |
| Unique document candidate URLs | 1,268 |
| PDF responses confirmed by HTTP 200 and PDF MIME type | 1,029 |
| Unresolved document candidates | 239 |
| Distinct document/source/link-text relationships | 3,587 |

The 7,490 attempts include failures and non-HTML responses. The number of
successfully retrieved HTML pages cannot be inferred from that total.
HTTP status and media type alone cannot establish file contents or accessibility.

The historical summary was checked against the project handoff, which reports
additional offline validation of the original CSVs. Raw records are excluded
from this distribution, so the totals cannot be independently recalculated here.
These results do not establish complete municipal coverage. The generalized
offline application has not been validated against a live municipality.

The Town did not commission or fund development. Findings, reports and analysis
were shared with the Town. The software source was not transferred.

### How the historical prototype evolved

The first Python prototype used Requests and Beautiful Soup. Website access
restrictions limited its usefulness. A subsequent Playwright and Chromium
prototype enabled browser-based page discovery, but document inspection still
produced unexpected responses.

After page discovery and document inspection were separated into two browser
tabs, user-reported smoke tests showed a change from 0 to 39 confirmed PDFs
out of 40 candidates per test. The intermediate CSVs were not recovered.
This observation cannot establish precision or recall.

## How it works

```mermaid
flowchart TD
    A["JSON<br/>configuration"] --> C["Validate URLs and<br/>discover documents"]
    B["Supplied offline<br/>responses"] --> C
    C --> D["Record documents<br/>and source links"]
    D --> E["Save checkpoint"]
    E -. "Validate and resume" .-> C
    E -->|Completed run| F["Generate deterministic reports"]
    F --> G["Publish and verify inventory"]
    G --> H["pages.csv · documents.csv<br/>links.csv · provenance.csv<br/>summary.txt · manifest.json"]
```

[Configuration](docs/configuration.md) sets scope and limits.
[Offline discovery](municipal_crawler.py) resolves links against effective
URLs and records which pages link to each document. The demo saves the
initial queue and each completed page. [Recovery](docs/checkpoints.md)
validates saved work and restores pending pages, relationships and remaining
budgets. Only a completed run proceeds to [publication](docs/inventory-output.md),
which verifies the reports against the expected snapshot.

## Automated verification

With the virtual environment active, run the offline tests from the repository root.

```sh
python -B -m unittest discover -s tests
```

Tests cover fictional municipalities, malformed inputs, accounting, golden
CSV bytes, interrupted work, concurrent writers and repeated demo runs.
See [contributing](CONTRIBUTING.md) and [security boundaries](SECURITY.md).

## Product leadership and AI-assisted software engineering

**Robert A. Drabiuk** defined the municipal business problem, set requirements
and acceptance criteria, and approved architectural decisions. He directed
iterative development through scoped assignments, technical reviews and
acceptance decisions.

- **Defect discovery and review.** Drabiuk challenged assumptions about
  concurrent publication, checkpoint identity and mutable inputs. He requested
  reproductions, reviewed the findings and approved corrective designs and
  regression tests.
- **Performance evaluation.** He requested synthetic benchmarks at 100, 1,000
  and 5,000 page targets and reviewed the cost of saving a full checkpoint
  after every page. Checkpoint frequency remains an open design question for
  larger workloads.
- **Hands-on acceptance.** Before the final engineering commits, he ran the
  fictional demo on his Mac, observed checkpoint recovery, opened the generated
  inventory and reconciled the document and source counts. The committed
  engineering revision was verified separately in a clean environment.

**ChatGPT and Codex** assisted with design analysis, implementation, debugging,
defect reproduction, automated tests, benchmark execution and documentation.
Drabiuk reviewed the evidence and made product and acceptance decisions.
Running the toolkit requires no AI model, inference service or API key.

### Engineering records

This toolkit is a curated distribution of an earlier private engineering
initiative. It includes the generalized software, fictional examples, tests
and design records. The legacy browser crawler, raw operational evidence and
original Git history are excluded. Commit references in the engineering notes
identify revisions in the private repository.

- [Configuration decisions](docs/adr/0001-configuration-architecture.md)
- [Inventory and checkpoint decisions](docs/adr/0002-inventory-and-checkpoints.md)
- [Reproduced defects and synthetic performance measurements](docs/engineering-notes.md)

## Help shape the toolkit

**Municipal practitioners:** Try the fictional demo and pick a task you handle,
such as replacing a form linked from several departments. Which report would
you use? What information would you still need to assign follow-up work?

**Developers:** Run the tests, review the [inventory contract](docs/inventory-output.md)
and suggest a fictional example that exposes a missing case. Include the
expected result and what you observed.

**Interested in a future municipal pilot?** Describe the workflow you want
to evaluate, who would use the results and how you would measure success.
Follow the [contribution guidance](CONTRIBUTING.md). Share only synthetic
examples. Do not send live targets, credentials or municipal records.

Interest in a pilot creates no partnership or authorization. A pilot would
require separate approval, an agreed scope and operational safeguards.

## Operational limitations

Queue exhaustion cannot establish municipal coverage. Full checkpoint writes
grow expensive with larger runs. Live navigation, spreadsheet-safe delivery
and downstream compatibility verification remain outstanding. See the
[release checklist](docs/release-readiness.md) for the safeguards required
before operational use.

## About

Robert A. Drabiuk — enterprise product leadership, applied AI, technology strategy and civic technology.

GitHub: [rdrabiuk](https://github.com/rdrabiuk)

## License

[MIT License](LICENSE) · Copyright (c) 2026 Robert A. Drabiuk
