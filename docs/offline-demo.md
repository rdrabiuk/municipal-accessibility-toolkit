# Run the fictional inventory

Complete the [environment setup](installation.md) and activate the virtual
environment. From the repository root run the following command.

```sh
python examples/offline_demo.py
```

The [demo script](../examples/offline_demo.py) uses the unchanged fictional
[example settings](../configs/example.json) with a new destination for each run.
Keep the example file as supplied. No live URL, browser, authentication or
external service is involved.

## Follow the progress

1. The script saves progress after processing the fictional home page.
2. A fresh crawler instance restores the checkpoint and reports one pending page.
3. Resume processes the boards page. It links to the same budget and to minutes.
4. Publication writes a fresh inventory and checks it against the expected snapshot.

The home and boards pages use different labels for one budget PDF. Its simulated
HTTP 200 response and PDF media type confirm one candidate. The minutes URL
ends in `.pdf` but returns HTTP 404. It remains unresolved. Expect two attempted
pages, two inspections, two candidates, one confirmed PDF, one unresolved
candidate and three link relationships. No file content or accessibility
assessment takes place.

## Inspect the retained evidence

Find the line beginning with `Directory:`. Open that folder relative to the
repository root. Each run creates a unique `output/demo-<UUID>/` directory.
Start with `summary.txt`. In a text editor, find the budget URL in `links.csv`
twice and in `documents.csv` once. Compare `pages.csv` to `provenance.csv`
and inspect the five artifact entries in `manifest.json`. Avoid opening raw
CSV files as spreadsheets. See the [output contract](inventory-output.md).

The fixed fictional timestamps and ordered evidence produce identical CSV and
summary bytes across runs. The new destination changes the configuration hash
and manifest snapshot. The separate [checkpoint](checkpoints.md) uses its own
execution UUID and token under `output/.checkpoints/`. These are independent
of the directory suffix. The demo never resumes another invocation or deletes
old output. The ignored output tree remains on disk and may accumulate over time.

## Text output and failures

Progress and results are plain text on standard output. To save a transcript,
redirect to a new file in an existing writable directory. Shell redirection can
overwrite an existing transcript. Errors go to standard error with a nonzero
exit status. The text uses headings and numbered steps without color or cursor
movement. No formal accessibility or assistive-technology testing is claimed.

- Configuration failure or unexpected results: check the original fictional
  example and ensure the checkout is complete.
- Permission or filesystem failure: check the [compatibility matrix](installation.md)
  and use a writable local checkout. Preserve incomplete data for investigation.
- Busy lock or occupied directory: stop and check ownership. Never remove a
  lock based on its age. Follow the [recovery guidance](checkpoints.md).
- Verification failure: treat the inventory as unverified. Preserve it for
  investigation. Running the demo again creates a separate inventory.
