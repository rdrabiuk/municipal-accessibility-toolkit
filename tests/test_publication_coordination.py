"""Schedule two cooperating publishers at exact filesystem boundaries."""

import json
import os
from dataclasses import replace
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import crawler_config as config
import crawler_publication as pub
from tests.test_outputs import ROOT, golden_run

WORKER = """
import sys
from dataclasses import replace
from pathlib import Path
import crawler_config as config
import crawler_publication as pub
from tests.test_outputs import golden_run
root, target, operation = sys.argv[1:]
config.PROJECT_ROOT = Path(root)
run = golden_run()
run.config = replace(run.config, output=config.OutputConfig(Path(root, 'output', target)))
try:
    if operation == 'verify':
        pub.verify_inventory(run.config)
    else:
        pub.publish_inventory(run)
        pub.verify_inventory(run.config)
except (pub.PublicationError, OSError) as exc:
    print('refused:', exc)
else:
    print('verified')
"""


@unittest.skipUnless(os.name == "posix", "Local POSIX publication")
class CoordinationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name).resolve()
        self.enterContext(patch.object(config, "PROJECT_ROOT", self.project))
        self.root = self.project / "output"
        self.lock = self.root / pub.LOCK

    def inventory(self, target):
        run = golden_run()
        run.config = replace(run.config, output=config.OutputConfig(self.root / target))
        return run

    def worker(self, target, operation="publish"):
        return subprocess.check_output(
            [sys.executable, "-BS", "-c", WORKER, str(self.project), target, operation],
            cwd=ROOT, text=True, timeout=10).strip()

    def race(self, first, second):
        # Pause after inspecting the parent but before creating the final component.
        run = self.inventory(first)
        mkdir = os.mkdir
        results = []

        def pause(part, *args, **kwargs):
            if part == Path(first).name:
                owner = self.lock.stat()
                results.append(self.worker(second))
                self.assertTrue(os.path.samestat(owner, self.lock.stat()))
                self.assertFalse((self.root / second / pub.MANIFEST).exists())
            return mkdir(part, *args, **kwargs)

        with patch("os.mkdir", pause):
            pub.publish_inventory(run)
        self.assertEqual(len(results), 1)
        self.assertIn("Writer lock exists", results[0])
        self.assertFalse(self.lock.exists())
        self.assertEqual(self.worker(first, "verify"), "verified")

    def test_reproduced_child_pauses_before_mkdir(self):
        self.race("town/child", "town")

    def test_parent_pauses_before_mkdir(self):
        self.race("town", "town/child")

    def test_same_target(self):
        self.race("town", "town")

    def test_unrelated_writers_serialized_then_allowed(self):
        self.race("town", "other")
        self.assertFalse((self.root / "other").exists())
        self.assertEqual(self.worker("other"), "verified")

    def test_completed_parent_remains_valid(self):
        pub.publish_inventory(self.inventory("town"))
        self.assertIn("Cannot nest", self.worker("town/child"))
        self.assertEqual(self.worker("town", "verify"), "verified")

    def test_completed_child_remains_valid(self):
        pub.publish_inventory(self.inventory("town/child"))
        self.assertIn("empty directory", self.worker("town"))
        self.assertEqual(self.worker("town/child", "verify"), "verified")

    def test_racing_initial_root_creation(self):
        # Both publishers enter mkdir("output") before the first one completes.
        mkdir = os.mkdir
        results = []

        def pause(part, *args, **kwargs):
            if part == "output":
                self.assertFalse(self.root.exists())
                results.append(self.worker("other"))
            return mkdir(part, *args, **kwargs)

        with patch("os.mkdir", pause):
            pub.publish_inventory(self.inventory("town"))
        self.assertEqual(results, ["verified"])
        for target in ("other", "town"):
            self.assertEqual(self.worker(target, "verify"), "verified")

    def test_abandoned_root_lock_preserved(self):
        self.root.mkdir()
        self.lock.write_bytes(b"abandoned")
        os.utime(self.lock, (1, 1))
        self.assertIn("Writer lock exists", self.worker("town/child"))
        self.assertEqual(self.lock.read_bytes(), b"abandoned")
        self.assertFalse((self.root / "town").exists())

    def test_readers_and_lock_ownership_during_cleanup(self):
        pub.publish_inventory(self.inventory("done"))
        sync = pub._sync_directory
        results = []

        def pause(fd):
            if self.lock.exists() and (self.root / "new" / pub.MANIFEST).exists():
                results.append(self.worker("done", "verify"))
                results.append(self.worker("new/child"))
            sync(fd)

        with patch.object(pub, "_sync_directory", pause):
            pub.publish_inventory(self.inventory("new"))
        self.assertEqual(results[0], "verified")
        self.assertIn("Writer lock exists", results[1])

    def test_lock_replaced_by_another_owner_is_preserved(self):
        with self.assertRaisesRegex(pub.PublicationError, "Foreign lock preserved"):
            with pub._directory(self.inventory("town").config, create=True):
                self.lock.unlink()
                self.lock.write_bytes(b"another writer")
        self.assertEqual(self.lock.read_bytes(), b"another writer")

    def test_reserved_names(self):
        path = self.project / "example.json"
        data = json.loads((ROOT / "configs/example.json").read_bytes())
        for target in (pub.LOCK, ".publisher.lock", ".checkpoints/run", "a/.CHECKPOINTS",
                       "a/.checkpoint.lock", "a/.publishing-test"):
            data["output"]["directory"] = "output/" + target
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(config.ConfigError, "reserved"):
                config.load_config(path)
            with self.assertRaisesRegex(pub.PublicationError, "Reserved"):
                pub.publish_inventory(self.inventory(target))
        self.assertFalse(self.root.exists())

    def test_nonregular_files_do_not_block(self):
        pub.publish_inventory(self.inventory("town"))
        for name in ("pages.csv", pub.MANIFEST):
            path = self.root / "town" / name
            original = path.read_bytes()
            path.unlink()
            os.mkfifo(path)
            self.assertIn("Expected regular file", self.worker("town", "verify"))
            path.unlink()
            path.mkdir()
            self.assertIn("Expected regular file", self.worker("town", "verify"))
            path.rmdir()
            path.write_bytes(original)
