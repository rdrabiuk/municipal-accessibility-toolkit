"""Exercise the documented demo in disposable copies, never operational output."""

import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = "examples/offline_demo.py"


@unittest.skipUnless(os.name == "posix", "Local POSIX publication")
class OfflineDemoTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / "output"
        for name in (SCRIPT, "configs/example.json", "crawler_checkpoint.py", "crawler_config.py",
                     "crawler_output.py", "crawler_publication.py", "municipal_crawler.py"):
            target = self.root / name
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(ROOT / name, target)

    def invoke(self, *args, success=True):
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        result = subprocess.run([sys.executable, *(args or (SCRIPT,))], cwd=self.root, env=env,
                                capture_output=True, text=True, timeout=15)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Demo failed", result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            self.assertNotIn("Published and verified", result.stdout)
        return result

    def inventory(self):
        text = self.invoke().stdout
        path = self.root / text.split("Directory: ")[1].splitlines()[0]
        self.assertEqual(path.parent, self.output)
        self.assertTrue(path.name.startswith("demo-"))
        return {p.name: p.read_bytes() for p in path.iterdir()}

    def test_documented_invocation_redirected_text(self):
        text = self.invoke().stdout
        self.assertTrue(all(c.isprintable() or c == "\n" for c in text))
        for phrase in ("fictional", "No external website", "Saved a checkpoint after 1 page",
                       "Restored the checkpoint with 1 page remaining", "2 pages in total",
                       "Confirmed PDFs: 1", "Unresolved: 1", "Document links across both pages: 3",
                       "HTTP 404", "does not establish accessibility",
                       "summary.txt", "links.csv"):
            self.assertIn(phrase, text)
        self.assertLess(text.index("Progress"), text.index("Results"))
        self.assertLess(text.index("Results"), text.index("Inspect the inventory"))

    def test_checkpoint_and_verified_publication(self):
        data = self.inventory()
        self.assertEqual(set(data), {"manifest.json", "summary.txt", "documents.csv", "links.csv",
                                     "pages.csv", "provenance.csv"})
        manifest = json.loads(data.pop("manifest.json"))
        self.assertEqual(set(manifest["artifacts"]), set(data))
        for name, raw in data.items():
            self.assertEqual(hashlib.sha256(raw).hexdigest(), manifest["artifacts"][name]["sha256"])
        state_path, = self.output.glob(".checkpoints/*/*/state.json")
        state = json.loads(state_path.read_bytes())
        self.assertEqual(state["status"], "queue_exhausted")
        self.assertEqual((state["sequence"], state["page_attempts"], state["document_inspections"]),
                         (4, 2, 2))
        self.assertEqual(state["verified_snapshot_sha256"], manifest["snapshot_sha256"])
        self.assertEqual(state["config_sha256"], state_path.parent.parent.name)
        self.assertTrue(state_path.with_name("execution.json").is_file())
        links = list(csv.DictReader(data["links.csv"].decode("utf-8-sig").splitlines()))
        self.assertEqual(len(links), 3)
        self.assertEqual(len({r["source_page_url"] for r in links if r["document_type"] == "pdf"}), 2)

    def test_repeat_preserves_previous_files(self):
        first = self.inventory()
        path, = self.output.glob("demo-*")
        second = self.inventory()
        self.assertEqual(len(list(self.output.glob("demo-*"))), 2)
        states = list(self.output.glob(".checkpoints/*/*/state.json"))
        self.assertEqual(len(states), 2)
        self.assertEqual(len({json.loads(p.read_bytes())["execution_id"] for p in states}), 2)
        self.assertEqual(first, {p.name: p.read_bytes() for p in path.iterdir()})
        for key in ("config_sha256", "snapshot_sha256"):
            self.assertNotEqual(json.loads(first["manifest.json"])[key], json.loads(second["manifest.json"])[key])
        for name in first.keys() - {"manifest.json"}:
            self.assertEqual(first[name], second[name])

    def test_existing_destination_refused(self):
        path = self.output / "demo-fixed"
        path.mkdir(parents=True)
        marker = path / "manifest.json"
        marker.write_bytes(b"keep")
        result = self.invoke("-ISB", "-c", "import sys; sys.path.insert(0,'examples'); "
                             "import offline_demo; offline_demo.uuid4=lambda:'fixed'; "
                             "sys.exit(offline_demo.main())", success=False)
        self.assertIn("empty directory", result.stderr)
        self.assertEqual(list(path.iterdir()), [marker])
        self.assertEqual(marker.read_bytes(), b"keep")

    def test_busy_publisher_lock_preserved(self):
        self.output.mkdir()
        lock = self.output / ".publication.lock"
        lock.write_bytes(b"busy")
        result = self.invoke(success=False)
        self.assertIn("lock", result.stderr)
        self.assertEqual(lock.read_bytes(), b"busy")
        self.assertFalse(list(self.output.glob("demo-*")))

    def test_invalid_config_fails_before_output(self):
        (self.root / "configs/example.json").write_text("{}")
        self.invoke(success=False)
        self.assertFalse(self.output.exists())

    def test_changed_budget_does_not_publish_misleading_results(self):
        path = self.root / "configs/example.json"
        settings = json.loads(path.read_text())
        settings["crawl"]["max_pages"] = 1
        path.write_text(json.dumps(settings))
        self.assertIn("Unexpected demo results", self.invoke(success=False).stderr)
        self.assertFalse(list(self.output.glob("demo-*")))

    def test_offline_without_browser_or_network(self):
        self.invoke("-ISB", "-c", """
import sys, runpy
def audit(event, args):
    if (event.startswith("socket.") or event in {"subprocess.Popen", "os.system", "os.posix_spawn"}
            or (event == "import" and args[0].startswith("playwright"))):
        raise AssertionError(event)
sys.addaudithook(audit)
runpy.run_path("examples/offline_demo.py", run_name="__main__")
""")
