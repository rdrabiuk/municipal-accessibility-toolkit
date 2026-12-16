"""Filesystem tests use isolated project roots and fictional offline responses."""

import errno
import json
import os
from dataclasses import replace
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import crawler_config as config
import crawler_publication as publication
from crawler_output import serialize_inventory
from crawler_publication import (ARTIFACTS, LOCK, MANIFEST, PublicationError,
                                 publish_inventory, verify_inventory)
from tests.test_outputs import GOLDEN, ROOT, golden_run


@unittest.skipUnless(os.name == "posix", "POSIX publication tests")
class PublicationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.enterContext(patch.object(config, "PROJECT_ROOT", self.root))
        self.run_data = golden_run()
        self.cfg = self.run_data.config
        self.directory = self.cfg.output.directory
        self.manifest = self.directory / MANIFEST

    def publish(self):
        return publish_inventory(self.run_data)

    def verify(self):
        return verify_inventory(self.cfg)

    def test_verified_bytes_and_manifest(self):
        expected = serialize_inventory(self.run_data)
        manifest = self.publish()
        self.assertEqual(manifest, json.loads(self.manifest.read_bytes()))
        self.assertEqual(self.verify(), expected)
        self.assertEqual(expected, {name: (GOLDEN / name).read_bytes() for name in ARTIFACTS})
        self.assertEqual(set(os.listdir(self.directory)), {*ARTIFACTS, MANIFEST})
        self.assertEqual(manifest["artifacts"]["links.csv"]["records"], 4)
        self.assertTrue(manifest["metrics"]["queue_exhausted"])

    def test_existing_empty_directory(self):
        self.directory.mkdir(parents=True)
        self.publish()
        self.assertEqual(len(self.verify()), 5)

    def test_unrelated_and_completed_files_preserved(self):
        self.directory.mkdir(parents=True)
        extra = self.directory / "private.txt"
        extra.write_bytes(b"unrelated")
        with self.assertRaises(PublicationError):
            self.publish()
        self.assertEqual(extra.read_bytes(), b"unrelated")
        extra.unlink()
        self.publish()
        old = self.manifest.read_bytes()
        with self.assertRaises(PublicationError):
            self.publish()
        self.assertEqual(self.manifest.read_bytes(), old)
        self.verify()

    def test_reject_nested_run(self):
        self.publish()
        self.run_data.config = replace(self.cfg, output=config.OutputConfig(self.directory / "nested"))
        with self.assertRaises(PublicationError):
            self.publish()
        self.verify()

    def test_no_creation_by_reader(self):
        with self.assertRaises(FileNotFoundError):
            self.verify()
        self.assertFalse(self.directory.parent.exists())

    def test_forged_paths_rejected(self):
        root = self.root / "output"
        for destination in (root, self.root / "outside", root / ".." / "outside"):
            self.run_data.config = replace(self.cfg, output=config.OutputConfig(destination))
            with self.assertRaises(PublicationError):
                self.publish()
        self.assertFalse(root.exists())

    def test_root_symlink_after_validation(self):
        self.directory.parent.symlink_to(self.root)
        with self.assertRaises(OSError):
            self.publish()
        self.assertFalse((self.root / "town-a").exists())

    def test_intermediate_symlink_inside_root(self):
        actual = self.directory.parent / "actual"
        actual.mkdir(parents=True)
        self.directory.symlink_to(actual)
        with self.assertRaises(config.ConfigError):
            config.load_config(ROOT / "configs/example.json")
        self.run_data.config = replace(self.cfg, output=config.OutputConfig(self.directory / "child"))
        with self.assertRaises(OSError):
            self.publish()
        self.assertFalse(list(actual.iterdir()))

    def test_symlink_at_destination(self):
        self.directory.mkdir(parents=True)
        target = self.root / "outside"
        (self.directory / "pages.csv").symlink_to(target)
        with self.assertRaises(PublicationError):
            self.publish()
        self.assertFalse(target.exists())

    def test_reader_refuses_symlinks_even_when_content_matches(self):
        self.publish()
        for name in (*ARTIFACTS, MANIFEST):
            file = self.directory / name
            saved = self.root / name
            file.rename(saved)
            file.symlink_to(saved)
            with self.assertRaises(OSError):
                self.verify()
            file.unlink()
            saved.rename(file)

    def test_existing_lock_not_removed_by_age(self):
        self.directory.mkdir(parents=True)
        lock = self.directory / LOCK
        lock.write_bytes(b"abandoned")
        os.utime(lock, (1, 1))
        with self.assertRaisesRegex(PublicationError, "lock"):
            self.publish()
        self.assertEqual(lock.read_bytes(), b"abandoned")

    def test_competing_process(self):
        script = """
import sys
from pathlib import Path
import crawler_config
from crawler_publication import publish_inventory, PublicationError
from tests.test_outputs import golden_run
crawler_config.PROJECT_ROOT = Path(sys.argv[1])
try:
    publish_inventory(golden_run())
except PublicationError as exc:
    assert 'lock' in str(exc)
else:
    raise AssertionError('second writer admitted')
"""
        with publication._directory(self.cfg, create=True):
            subprocess.run([sys.executable, "-BS", "-c", script, str(self.root)],
                           cwd=ROOT, check=True, timeout=15)
            self.assertEqual(os.listdir(self.directory), [])
            self.assertTrue((self.root / "output" / LOCK).exists())
        self.publish()
        self.verify()

    def test_temporary_leftovers(self):
        self.publish()
        leftover = self.directory / ".publishing-orphan"
        leftover.write_bytes(b"partial")
        with self.assertRaises(PublicationError):
            self.verify()
        with self.assertRaises(PublicationError):
            self.publish()
        self.assertTrue(leftover.exists())

    def test_atomic_install_cannot_replace_existing_name(self):
        self.directory.mkdir(parents=True)
        old = self.directory / "pages.csv"
        old.write_bytes(b"original")
        with publication._directory(self.cfg, create=False) as fd:
            with self.assertRaises(FileExistsError):
                publication._atomic_write(fd, old.name, b"replacement")
        self.assertEqual(old.read_bytes(), b"original")
        self.assertEqual(os.listdir(self.directory), [old.name])

    def test_write_failure_cleans_owned_temp(self):
        self.directory.mkdir(parents=True)
        real = os.fdopen

        def broken(fd, mode):
            stream = real(fd, mode)
            stream.write = Mock(side_effect=OSError(errno.ENOSPC, "full"))
            return stream

        with patch.object(os, "fdopen", broken), self.assertRaises(OSError):
            self.publish()
        self.assertFalse(os.listdir(self.directory))

    def test_file_sync_failure_before_install(self):
        self.directory.mkdir(parents=True)
        with patch("os.fsync", side_effect=[OSError(errno.EIO, "sync"), None]), \
                self.assertRaises(OSError):
            self.publish()
        self.assertFalse(os.listdir(self.directory))

    def test_interrupted_initial_publication(self):
        real = os.link
        installed = []

        def fail_third(source, dest, **kwargs):
            if len(installed) == 2:
                raise OSError(errno.EIO, "interrupted")
            real(source, dest, **kwargs)
            installed.append(dest)

        with patch("os.link", fail_third), self.assertRaises(OSError):
            self.publish()
        self.assertEqual(set(os.listdir(self.directory)), set(ARTIFACTS[:2]))
        with self.assertRaises(PublicationError):
            self.verify()
        with self.assertRaises(PublicationError):
            self.publish()

    def test_manifest_last_and_failure(self):
        real = os.link
        order = []

        def fail_manifest(source, dest, **kwargs):
            order.append(dest)
            if dest == MANIFEST:
                raise OSError(errno.EIO, "manifest install")
            real(source, dest, **kwargs)

        with patch("os.link", fail_manifest), self.assertRaises(OSError):
            self.publish()
        self.assertEqual(order, [*ARTIFACTS, MANIFEST])
        self.assertEqual(set(os.listdir(self.directory)), set(ARTIFACTS))
        with self.assertRaises(PublicationError):
            self.verify()

    def test_interrupted_replacement_with_previous_manifest(self):
        self.publish()
        old = self.manifest.read_bytes()
        # Simulate an interrupted generation externally. No publisher overwrite API.
        self.run_data.pages["https://town-a.example/"].title = "Another title"
        new = serialize_inventory(self.run_data)
        temp = self.directory / "test-replacement"
        temp.write_bytes(new["pages.csv"])
        os.replace(temp, self.directory / "pages.csv")
        self.assertEqual(old, self.manifest.read_bytes())
        with self.assertRaises(PublicationError):
            self.verify()

    def test_missing_or_modified_artifacts(self):
        self.publish()
        for name in ARTIFACTS:
            file = self.directory / name
            original = file.read_bytes()
            file.unlink()
            with self.assertRaises(PublicationError):
                self.verify()
            file.write_bytes(original[:-1] + b"!")
            with self.assertRaises(PublicationError):
                self.verify()
            file.write_bytes(original)

    def test_manifest_schema(self):
        original = self.publish()
        for bad in (b"{", b"null", b"[]", b'{"a":1,"a":1}', b'{"x":NaN}', b"\xff"):
            self.manifest.write_bytes(bad)
            with self.assertRaises(PublicationError):
                self.verify()
        for key, value in (("manifest_version", 2), ("output_format_version", True),
                           ("extra", 1), ("snapshot_sha256", "wrong"),
                           ("metrics", {}), ("execution_mode", "live"),
                           ("artifacts", {"../other": {}})):
            with self.subTest(key=key):
                self.manifest.write_text(json.dumps({**original, key: value}))
                with self.assertRaises(PublicationError):
                    self.verify()

    def test_wrong_artifact_evidence(self):
        original = self.publish()
        for key, value in (("size", 1), ("sha256", "fake"), ("records", True)):
            bad = json.loads(json.dumps(original))
            bad["artifacts"]["pages.csv"][key] = value
            self.manifest.write_text(json.dumps(bad))
            with self.assertRaises(PublicationError):
                self.verify()

    def test_fingerprint_order_and_location(self):
        self.publish()
        changed = replace(self.cfg, start_urls=self.cfg.start_urls[::-1])
        with self.assertRaises(PublicationError):
            verify_inventory(changed)
        expected = config.config_fingerprint(self.cfg)
        with patch.object(config, "PROJECT_ROOT", self.root / "other"):
            self.assertEqual(config.config_fingerprint(golden_run().config), expected)

    def test_reader_returns_checked_bytes(self):
        self.publish()
        result = self.verify()
        (self.directory / "links.csv").write_bytes(b"later")
        self.assertEqual(result["links.csv"], (GOLDEN / "links.csv").read_bytes())

    def test_changed_intermediate_file(self):
        self.directory.parent.write_bytes(b"existing")
        with self.assertRaises(NotADirectoryError):
            self.publish()
        self.assertEqual(self.directory.parent.read_bytes(), b"existing")

    def test_budget_status_in_manifest(self):
        from municipal_crawler import OfflineCrawler, OfflineResponse
        cfg = replace(self.cfg, crawl=replace(self.cfg.crawl, max_pages=1, max_documents=1))
        page = OfflineResponse(200, "text/html", (("/next", "Next"), ("/other.pdf", "Other")))
        run = OfflineCrawler(cfg, {cfg.start_urls[0]: page}).run()
        evidence = publish_inventory(run)["metrics"]
        self.assertEqual((evidence["pending"], evidence["deferred"]), (1, 1))
        self.assertFalse(evidence["queue_exhausted"])
        self.assertTrue(evidence["page_limit_reached"] and evidence["document_limit_reached"])
        self.assertEqual(verify_inventory(cfg), serialize_inventory(run))

    def test_directory_sync_error_after_install(self):
        self.directory.mkdir(parents=True)
        with patch.object(publication, "_sync_directory", side_effect=[OSError(errno.EIO, "sync"), None]), \
                self.assertRaises(OSError):
            self.publish()
        self.assertEqual((self.directory / ARTIFACTS[0]).read_bytes(),
                         (GOLDEN / ARTIFACTS[0]).read_bytes())
        with self.assertRaises(PublicationError):
            self.verify()

    def test_manifest_changed_during_verification(self):
        self.publish()
        real = publication._read

        def changed(fd, name):
            data = real(fd, name)
            if name == "summary.txt":
                self.manifest.write_bytes(b"{}")
            return data

        with patch.object(publication, "_read", changed), self.assertRaises(PublicationError):
            self.verify()

    def test_unexpected_serialized_name_never_written(self):
        data = serialize_inventory(self.run_data)
        data["../other"] = b"extra"
        with patch.object(publication, "serialize_inventory", return_value=data), \
                self.assertRaises(PublicationError):
            self.publish()
        self.assertFalse(self.directory.parent.exists())

    def test_inconsistent_manifest_totals(self):
        manifest = self.publish()
        manifest["metrics"]["confirmed"] = 2
        self.manifest.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(PublicationError, "totals"):
            self.verify()

    def test_unstarted_run_does_not_create_directory(self):
        from municipal_crawler import OfflineCrawler
        with self.assertRaises(PublicationError):
            publish_inventory(OfflineCrawler(self.cfg, {}))
        self.assertFalse(self.directory.parent.exists())

    def test_sync_unsupported_on_directory(self):
        with patch("os.fsync", side_effect=OSError(errno.EINVAL, "unsupported")), \
                self.assertRaisesRegex(PublicationError, "synchronization unsupported"):
            publication._sync_directory(123)

    def test_verifier_rejects_active_lock(self):
        self.publish()
        lock = self.directory / LOCK
        lock.touch()
        with self.assertRaises(PublicationError):
            self.verify()
        self.assertTrue(lock.exists())

    def test_independent_manifest_digests_and_counts(self):
        import csv
        import hashlib
        from dataclasses import asdict
        from io import StringIO

        self.publish()
        manifest = json.loads(self.manifest.read_bytes())

        def digest(value):
            encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
            return hashlib.sha256(encoded.encode()).hexdigest()

        self.assertEqual(manifest.pop("snapshot_sha256"), digest(manifest))
        settings = asdict(self.cfg)
        settings.update(allowed_hosts=["town-a.example", "www.town-a.example"],
                        output={"directory": "town-a"})
        self.assertEqual(manifest["config_sha256"], digest(settings))
        for name, entry in manifest["artifacts"].items():
            data = (self.directory / name).read_bytes()
            self.assertEqual(entry["size"], len(data))
            self.assertEqual(entry["sha256"], hashlib.sha256(data).hexdigest())
            if name.endswith(".csv"):
                records = list(csv.reader(StringIO(data.decode("utf-8-sig"))))
                self.assertEqual(entry["records"], len(records) - 1)

    def test_csv_disagrees_with_internally_consistent_manifest(self):
        import hashlib
        from crawler_output import Metrics, format_summary

        original = self.publish()
        for changes in (dict(html=0, other_pages=1, linked_pages=0, effective_linked_pages=0), dict(confirmed_pdfs=0),
                        dict(text_exclusions=2), dict(synthetic=0), dict(pairs=4),
                        dict(effective_linked_pages=0), dict(linked_pages=0, effective_linked_pages=0)):
            with self.subTest(changes=changes):
                manifest = json.loads(json.dumps(original))
                manifest["metrics"].update(changes)
                summary = format_summary(self.cfg.municipality.name, Metrics(**manifest["metrics"])).encode()
                (self.directory / "summary.txt").write_bytes(summary)
                manifest["artifacts"]["summary.txt"] = {
                    "size": len(summary), "sha256": hashlib.sha256(summary).hexdigest()}
                del manifest["snapshot_sha256"]
                payload = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
                manifest["snapshot_sha256"] = hashlib.sha256(payload).hexdigest()
                self.manifest.write_text(json.dumps(manifest))
                with self.assertRaisesRegex(PublicationError, "CSV evidence"):
                    self.verify()

    def test_direct_response_and_deferred_response_verified(self):
        from municipal_crawler import OfflineCrawler, OfflineResponse
        cfg = replace(self.cfg, start_urls=("https://town-a.example/",),
                      crawl=replace(self.cfg.crawl, max_documents=1))
        responses = {cfg.start_urls[0]: OfflineResponse(200, "text/html", (("/a", "A"), ("/b", "B"))),
                     "https://town-a.example/a": OfflineResponse(200, "application/pdf"),
                     "https://town-a.example/b": OfflineResponse(200, "application/pdf")}
        run = OfflineCrawler(cfg, responses).run()
        report = publish_inventory(run)["metrics"]
        self.assertEqual((report["direct_responses"], report["direct_inspections"], report["deferred"]),
                         (2, 1, 1))
        self.assertEqual(verify_inventory(cfg), serialize_inventory(run))

    def test_final_manifest_sync_error_logically_valid(self):
        sync = publication._sync_directory

        def fail_after_manifest(fd):
            if MANIFEST in os.listdir(fd):
                raise OSError(errno.EIO, "directory synchronization failed")
            sync(fd)

        with patch.object(publication, "_sync_directory", fail_after_manifest), \
                self.assertRaises(OSError) as error:
            self.publish()
        self.assertIn("Durability is unverified", error.exception.__notes__[0])
        self.assertFalse((self.directory.parent / LOCK).exists())
        self.assertEqual(self.verify(), serialize_inventory(self.run_data))
        with self.assertRaises(PublicationError):
            self.publish()

    def test_unsupported_platform(self):
        with patch.object(publication, "SUPPORTED", False), \
                self.assertRaisesRegex(PublicationError, "POSIX"):
            self.publish()
        self.assertFalse(self.directory.parent.exists())

    def test_unsupported_hard_links(self):
        with patch("os.link", side_effect=OSError(errno.ENOTSUP, "unsupported")), \
                self.assertRaisesRegex(PublicationError, "hard links"):
            self.publish()
        self.assertEqual(os.listdir(self.directory), [])
        self.assertFalse((self.directory.parent / LOCK).exists())
