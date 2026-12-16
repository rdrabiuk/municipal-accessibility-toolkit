"""Run the fictional inventory from a checkout without installing packages."""

import sys
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

# Direct script invocation puts examples/ on the import path, not its parent.
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from crawler_checkpoint import publish_execution, resume_execution, start_execution
from crawler_config import load_config
from crawler_output import metrics
from crawler_publication import verify_inventory
from municipal_crawler import OfflineResponse


def clock():
    return "2026-09-01T12:00:00+00:00"


def demonstrate():
    config = load_config(ROOT / "configs/example.json")
    if config.start_urls != ("https://town-a.example/", "https://www.town-a.example/boards/"):
        raise ValueError("Use the original fictional starting URLs in configs/example.json")
    destination = ROOT / "output" / f"demo-{uuid4()}"
    config = replace(config, output=replace(config.output, directory=destination))
    home, boards = config.start_urls
    budget = "https://town-a.example/media/7"
    minutes = "https://www.town-a.example/minutes.pdf"
    fixtures = {
        home: OfflineResponse(200, "text/html", (("/media/7", "Budget"),), title="Home"),
        boards: OfflineResponse(200, "text/html", ((budget, "Town budget"), (minutes, "Minutes")),
                                title="Boards"),
        budget: OfflineResponse(200, "application/pdf", filename="budget.pdf"),
        minutes: OfflineResponse(404, "text/html"),
    }

    print(f"Offline inventory demo for {config.municipality.name}")
    print("All evidence is fictional. No external website was contacted.")
    print("\nProgress")
    uid = start_execution(config, fixtures, clock=clock)
    partial = resume_execution(config, fixtures, uid, max_steps=1, clock=clock)
    print(f"1. Saved a checkpoint after {len(partial.pages)} page.")
    restored = resume_execution(config, fixtures, uid, max_steps=0, clock=clock)
    print(f"2. Restored the checkpoint with {len(restored.pending_pages)} page remaining.")
    complete = resume_execution(config, fixtures, uid, clock=clock)
    report = metrics(complete)
    if (report.html != 2 or report.candidates != 2 or report.relationships != 3
            or report.confirmed_pdfs != 1 or report.inspected_unresolved != 1
            or budget not in complete.documents or minutes not in complete.documents
            or not complete.documents[budget].confirmed or complete.documents[minutes].status != 404):
        raise ValueError("Unexpected demo results. Check the original fictional settings.")
    print(f"3. Finished processing {report.attempted} pages in total.")
    snapshot = publish_execution(config, fixtures, uid)
    artifacts = verify_inventory(config, expected_snapshot=snapshot)
    print("4. Published and verified a fresh inventory.")

    print("\nResults")
    print(f"Document candidates: {report.candidates}. Confirmed PDFs: {report.confirmed_pdfs}. "
          f"Unresolved: {report.unresolved}.")
    print(f"Document links across both pages: {report.relationships}.")
    print(f"The budget PDF was linked from {complete.documents[budget].source_page_count} pages.")
    print(f"The minutes link returned HTTP {complete.documents[minutes].status} "
          "(page not found).")
    print("Confirmation checks HTTP status and media type only. It does not establish accessibility compliance.")
    print("\nInspect the inventory")
    print(f"Directory: {destination.relative_to(ROOT).as_posix()}")
    print("Read summary.txt first. Use a text editor to inspect links.csv and the other tables.")
    print("Verified files: " + ", ".join(sorted(artifacts)) + ", manifest.json")


def main():
    try:
        demonstrate()
    except (OSError, ValueError) as exc:
        print(f"Demo failed: {exc}", file=sys.stderr)
        print("Check configs/example.json and local output permissions. "
              "Preserve existing files and locks for review.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
