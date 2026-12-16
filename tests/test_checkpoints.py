"""Offline checkpoint acceptance tests. Every execution has an isolated project root."""

import errno
import json
import os
import subprocess
import sys
import tempfile
import unittest
import uuid
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import crawler_checkpoint as cp
import crawler_config as config
import crawler_publication as publication
from crawler_output import metrics, serialize_inventory
from municipal_crawler import OfflineCrawler, OfflineResponse
from tests.test_outputs import GOLDEN, ROOT, STAMP, golden_run

A = "https://town-a.example"
PDF = OfflineResponse(200, "application/pdf")


def clock():
    return STAMP


def html(*links, **kwargs):
    return OfflineResponse(200, "text/html", links, **kwargs)


@unittest.skipUnless(os.name == "posix", "POSIX checkpoint operations")
class Checkpoints(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.enterContext(patch.object(config, "PROJECT_ROOT", self.root))
        self.cfg = replace(config.load_config(ROOT / "configs/example.json"),
                           start_urls=(A + "/", A + "/media/1"))
        self.data = {
            A + "/": html(("/a", "A"), ("/b", "B"), ("/media/1", "First"),
                          ("/admin/page", "Skip"), ("/copy", "View PDF"), ("http://bad.example", "Bad")),
            A + "/media/1": PDF,
            A + "/a": html(("/direct", "Original"), ("/direct", "Copy"), ("two.pdf", "Two"),
                           effective_url=A + "/alias/"),
            A + "/alias/two.pdf": replace(PDF, filename="two.pdf", effective_url=A + "/files/2"),
            A + "/b": html(("/direct", "Other"), ("/more", "More"), ("/a", "Cycle")),
            A + "/direct": PDF,
            A + "/more": html(("/direct", "Later"), ("/missing.pdf", "Missing")),
        }

    def start(self):
        self.uid = cp.start_execution(self.cfg, self.data, clock=clock)
        self.path = (self.root / "output/.checkpoints" / config.config_fingerprint(self.cfg)
                     / self.uid / cp.STATE)
        return self.uid

    def resume(self, steps=None):
        return cp.resume_execution(self.cfg, self.data, self.uid, max_steps=steps, clock=clock)

    def state(self):
        return json.loads(self.path.read_bytes())

    def mutate(self, change):
        payload = self.state()
        del payload["checkpoint_sha256"]
        change(payload)
        self.path.write_bytes(cp._encode(payload))

    def publish(self, **kwargs):
        return cp.publish_execution(self.cfg, self.data, self.uid, **kwargs)

    def test_every_boundary_matches_uninterrupted(self):
        expected = OfflineCrawler(self.cfg, self.data, clock=clock).run()
        self.assertEqual(len(expected.pages), 5)
        for boundary in range(6):
            with self.subTest(boundary=boundary):
                self.start()
                self.resume(boundary)
                self.assertEqual(self.state()["sequence"], boundary + 1)
                actual = self.resume()
                self.assertEqual(metrics(actual), metrics(expected))
                self.assertEqual(serialize_inventory(actual), serialize_inventory(expected))
                self.assertEqual(actual._incoming, expected._incoming)
                self.assertEqual(actual.destinations, expected.destinations)
                self.assertEqual(actual.doc_sources, expected.doc_sources)
                self.assertEqual(self.state()["status"], "queue_exhausted")

    def test_pending_relationship_order(self):
        self.start()
        partial = self.resume(3)
        self.assertEqual(partial.pending_pages, (A + "/direct", A + "/more"))
        run = self.resume()
        doc = run.documents[A + "/direct"]
        self.assertEqual((doc.first_seen_from, doc.first_seen_link_text), (A + "/a", "Original"))
        self.assertEqual((doc.source_page_count, len(run.doc_sources[doc.url])), (3, 4))

    def test_no_reseed_no_reinspection(self):
        self.start()
        self.resume(3)
        with patch.object(OfflineCrawler, "initialize", side_effect=AssertionError("reseed")), \
                patch.object(OfflineCrawler, "_navigate", autospec=True,
                             side_effect=OfflineCrawler._navigate) as nav:
            self.resume()
        self.assertEqual([call.args[1] for call in nav.call_args_list],
                         [A + "/direct", A + "/more", A + "/missing.pdf"])

    def test_timestamps_not_regenerated(self):
        self.start()
        before = self.resume(2)
        later = cp.resume_execution(self.cfg, self.data, self.uid,
                                    clock=lambda: "2026-10-01T00:00:00+00:00")
        self.assertEqual(before.pages[A + "/"].fetched_at, later.pages[A + "/"].fetched_at)
        self.assertEqual(later.documents[A + "/media/1"].first_seen_at, STAMP)
        self.assertNotEqual(later.pages[A + "/b"].fetched_at, STAMP)

    def test_budget_and_terminal_noop(self):
        self.cfg = replace(self.cfg, crawl=replace(self.cfg.crawl, max_pages=4, max_documents=2))
        self.start()
        partial = self.resume(2)
        self.assertEqual((len(partial.pages), len(partial.checked_docs)), (2, 2))
        final = self.resume()
        self.assertEqual((len(final.pages), len(final.checked_docs), len(final.deferred_docs)), (4, 2, 1))
        self.assertEqual(self.state()["status"], "page_limit")
        saved = self.path.read_bytes()
        with patch.object(OfflineCrawler, "_navigate", side_effect=AssertionError("extra work")):
            again = self.resume()
            with self.assertRaises(RuntimeError):
                again.step()
        self.assertEqual(self.path.read_bytes(), saved)
        self.assertEqual(serialize_inventory(again),
                         serialize_inventory(OfflineCrawler(self.cfg, self.data, clock=clock).run()))

    def test_explicit_execution_selection(self):
        first = self.start()
        self.resume(2)
        second = self.start()
        self.assertNotEqual(first, second)
        self.assertEqual(len(self.resume(0).pages), 0)
        restored = cp.resume_execution(self.cfg, self.data, first, max_steps=0)
        self.assertEqual(len(restored.pages), 2)
        with self.assertRaises(TypeError):
            cp.resume_execution(self.cfg, self.data)

    def test_missing_checkpoint_never_creates_state(self):
        with self.assertRaises(FileNotFoundError):
            cp.resume_execution(self.cfg, self.data, str(uuid.uuid4()))
        self.assertFalse((self.root / "output").exists())

    def test_invalid_execution_id(self):
        for value in (None, "../town-a", "", "z" * 36, "00000000-0000-1000-8000-000000000000"):
            with self.assertRaises(cp.CheckpointError):
                cp.resume_execution(self.cfg, self.data, value)

    def test_duplicate_truncated_and_historical(self):
        self.start()
        for data in (b'{"queue":[]}', b'{"a":1,"a":1}', b'{"checkpoint_version":', b'[]', b'\xff'):
            self.path.write_bytes(data)
            with self.assertRaises(cp.CheckpointError):
                self.resume()
            self.assertEqual(self.path.read_bytes(), data)

    def test_digest_mismatch(self):
        self.start()
        state = self.state()
        state["sequence"] = 42
        self.path.write_text(json.dumps(state))
        with self.assertRaisesRegex(cp.CheckpointError, "digest"):
            self.resume()

    def test_version_identity_and_metadata(self):
        self.start()
        for key, value in (("checkpoint_version", 2), ("engine_version", 2), ("mode", "live"),
                           ("config_sha256", "bad"), ("execution_id", str(uuid.uuid4())),
                           ("sequence", True), ("page_attempts", False), ("document_inspections", 999),
                           ("verified_snapshot_sha256", "other"), ("status", "queue_exhausted")):
            with self.subTest(key=key):
                self.start()
                self.mutate(lambda s: s.update({key: value}))
                with self.assertRaises(cp.CheckpointError):
                    self.resume()

    def test_fixture_order_and_changes(self):
        self.start()
        self.data = dict(reversed(list(self.data.items())))
        self.resume(0)
        self.data[A + "/"] = replace(self.data[A + "/"], links=self.data[A + "/"].links[::-1])
        with self.assertRaisesRegex(cp.CheckpointError, "identity"):
            self.resume()

    def test_changed_configuration(self):
        self.start()
        cfg = replace(self.cfg, crawl=replace(self.cfg.crawl, max_pages=100))
        with self.assertRaises(FileNotFoundError):
            cp.resume_execution(cfg, self.data, self.uid)
        copied = self.path.parents[2] / config.config_fingerprint(cfg) / self.uid / cp.STATE
        copied.parent.mkdir(parents=True)
        copied.write_bytes(self.path.read_bytes())
        copied.with_name(cp.IDENTITY).write_bytes(self.path.with_name(cp.IDENTITY).read_bytes())
        with self.assertRaisesRegex(cp.CheckpointError, "identity"):
            cp.resume_execution(cfg, self.data, self.uid)

    def test_redigested_structural_conflicts(self):
        changes = [
            lambda s: s["pending_pages"].append(s["pending_pages"][0]),
            lambda s: s["pending_pages"].append(A + "/"),
            lambda s: s["pending_pages"].reverse(),
            lambda s: s["pending_pages"].append(A + "/admin/hidden"),
            lambda s: s["pending_pages"].append("https://town-b.example/"),
            lambda s: s["pages"][0].update(url=A + "/admin/a"),
            lambda s: s["pages"][0].update(document_links=True),
            lambda s: s["pages"][0].update(fetched_at="invalid"),
            lambda s: s["documents"][0].update(status=404),
            lambda s: s["sources"].clear(),
            lambda s: s["incoming"][A + "/direct"].reverse(),
            lambda s: s["destinations"][0].__setitem__(2, "https://town-b.example/"),
            lambda s: s["checked"].append("https://town-b.example/"),
            lambda s: s["synthetic"].clear(),
            lambda s: s.update(route_exclusions=-1),
        ]
        for number, change in enumerate(changes):
            with self.subTest(number=number):
                self.start()
                self.resume(2)
                self.mutate(change)
                before = self.path.read_bytes()
                with self.assertRaises(cp.CheckpointError):
                    self.resume()
                self.assertEqual(before, self.path.read_bytes())

    def test_interruption_inside_page(self):
        self.start()
        self.resume(1)
        old = self.path.read_bytes()
        real = OfflineCrawler._discover

        def interrupt(run, *args, **kwargs):
            real(run, *args, **kwargs)
            raise KeyboardInterrupt

        with patch.object(OfflineCrawler, "_discover", interrupt), self.assertRaises(KeyboardInterrupt):
            self.resume()
        self.assertEqual(self.path.read_bytes(), old)
        self.assertEqual(serialize_inventory(self.resume()),
                         serialize_inventory(OfflineCrawler(self.cfg, self.data, clock=clock).run()))

    def test_replace_failure(self):
        self.start()
        old = self.path.read_bytes()
        with patch("os.replace", side_effect=OSError(errno.EIO, "replace")), self.assertRaises(OSError):
            self.resume(1)
        self.assertEqual(self.path.read_bytes(), old)
        self.assertEqual(set(os.listdir(self.path.parent)), {cp.STATE, cp.IDENTITY})

    def test_sync_failure_before_replace(self):
        self.start()
        old = self.path.read_bytes()
        with patch("os.fsync", side_effect=[OSError(errno.EIO, "sync"), None]), self.assertRaises(OSError):
            self.resume(1)
        self.assertEqual(self.path.read_bytes(), old)

    def test_sync_failure_after_replace(self):
        self.start()
        with patch.object(publication, "_sync_directory",
                          side_effect=[OSError(errno.EIO, "sync"), None]), self.assertRaises(OSError) as caught:
            self.resume(1)
        self.assertIn("Crash durability unverified", str(caught.exception.__notes__))
        self.assertEqual(len(self.resume(0).pages), 1)

    def test_invalid_clock_preserves_valid_boundary(self):
        self.start()
        old = self.path.read_bytes()
        with self.assertRaises(cp.CheckpointError):
            cp.resume_execution(self.cfg, self.data, self.uid, clock=lambda: "2026-12-16")
        self.assertEqual(old, self.path.read_bytes())

    def test_unsupported_operations_fail_closed(self):
        with patch.object(publication, "SUPPORTED", False), self.assertRaises(publication.PublicationError):
            self.start()
        self.assertFalse((self.root / "output").exists())

    def test_repeated_resume_second_municipality(self):
        self.cfg = config.load_config(ROOT / "tests/fixtures/town_b.json")
        seed, = self.cfg.start_urls
        self.data = {seed: html(("agenda", "Agenda"), ("/files/get/9", "Report")),
                     seed + "agenda": html(("minutes.txt", "Minutes"))}
        self.start()
        self.resume(1)
        actual = self.resume(1)
        self.assertEqual(len(actual.documents), 2)
        self.assertEqual(serialize_inventory(actual),
                         serialize_inventory(OfflineCrawler(self.cfg, self.data, clock=clock).run()))

    def test_concurrent_resume_process(self):
        self.start()
        script = """
import sys
from pathlib import Path
import crawler_config as config, crawler_checkpoint as cp
from tests.test_outputs import golden_run
config.PROJECT_ROOT = Path(sys.argv[1])
run = golden_run()
try:
    cp.resume_execution(run.config, run._responses, sys.argv[2])
except cp.CheckpointError as exc:
    assert 'lock' in str(exc)
else:
    raise AssertionError('concurrent resume')
"""
        run = golden_run()
        uid = cp.start_execution(run.config, run._responses, clock=clock)
        with cp._owned(run.config, uid):
            subprocess.run([sys.executable, "-BS", "-c", script, str(self.root), uid],
                           cwd=ROOT, timeout=10, check=True)
        cp.resume_execution(run.config, run._responses, uid, clock=clock)

    def test_abandoned_lock(self):
        self.start()
        lock = self.path.parent / cp.LOCK
        lock.write_bytes(b"owner")
        os.utime(lock, (1, 1))
        with self.assertRaisesRegex(cp.CheckpointError, "lock"):
            self.resume()
        self.assertEqual(lock.read_bytes(), b"owner")

    def test_checkpoint_symlinks(self):
        self.start()
        for item in (self.path, *self.path.parents[:4]):
            backup = self.root / "backup"
            item.rename(backup)
            item.symlink_to(backup)
            with self.assertRaises(OSError):
                self.resume()
            item.unlink()
            backup.rename(item)

    def test_intervening_checkpoint_not_replaced(self):
        self.start()
        real = OfflineCrawler.step
        def substituted(run):
            real(run)
            self.path.write_bytes(b"foreign")
        with patch.object(OfflineCrawler, "step", substituted), self.assertRaises(cp.CheckpointError):
            self.resume(1)
        self.assertEqual(self.path.read_bytes(), b"foreign")

    def test_uuid_collision_preserves_original(self):
        existing = self.start()
        old = self.path.read_bytes()
        with patch.object(uuid, "uuid4", return_value=existing), self.assertRaises(FileExistsError):
            self.start()
        self.assertEqual(self.path.read_bytes(), old)

    def test_unexpected_temp_preserved(self):
        self.start()
        leftover = self.path.parent / ".state-incomplete"
        leftover.write_bytes(b"partial")
        with self.assertRaises(cp.CheckpointError):
            self.resume()
        self.assertTrue(leftover.exists())

    def test_publish_golden(self):
        run = golden_run()
        self.cfg, self.data = run.config, run._responses
        self.start()
        with self.assertRaises(cp.CheckpointError):
            self.publish()
        self.resume()
        self.assertIsNone(self.state()["verified_snapshot_sha256"])
        snapshot = self.publish()
        self.assertEqual(snapshot, self.state()["verified_snapshot_sha256"])
        self.assertEqual(len(os.listdir(self.cfg.output.directory)), 6)
        for name, data in publication.verify_inventory(self.cfg).items():
            self.assertEqual(data, (GOLDEN / name).read_bytes())
        with self.assertRaises(cp.CheckpointError):
            self.publish()
        self.assertEqual(snapshot, self.publish(reconcile=True))

    def test_publication_record_gap(self):
        self.start()
        self.resume()
        old = self.path.read_bytes()
        with patch("os.replace", side_effect=OSError("record failure")), self.assertRaises(OSError):
            self.publish()
        self.assertEqual(old, self.path.read_bytes())
        before = publication.verify_inventory(self.cfg)
        with self.assertRaises(publication.PublicationError):
            self.publish()
        self.publish(reconcile=True)
        self.assertEqual(before, publication.verify_inventory(self.cfg))

    def test_unrelated_publication_cannot_be_adopted(self):
        self.start()
        self.resume()
        self.publish()
        self.data[A + "/"] = html()
        self.start()
        self.resume()
        with self.assertRaises(publication.PublicationError):
            self.publish(reconcile=True)
        self.assertIsNone(self.state()["verified_snapshot_sha256"])

    @property
    def identity(self):
        return self.path.with_name(cp.IDENTITY)

    def test_reidentified_checkpoint_rejected(self):
        first = self.start()
        self.resume(2)
        first_path, first_state, first_identity = self.path, self.path.read_bytes(), self.identity.read_bytes()
        second = self.start()
        initial, identity = self.path.read_bytes(), self.identity.read_bytes()
        self.assertEqual(len(self.resume(0).pages), 0)
        self.assertNotEqual(json.loads(first_identity)["execution_token"],
                            json.loads(identity)["execution_token"])
        self.path.write_bytes(first_state)
        with self.assertRaises(cp.CheckpointError):
            self.resume()
        self.mutate(lambda s: s.update(execution_id=second))
        forged = self.path.read_bytes()
        with self.assertRaises(cp.CheckpointError):
            self.resume()
        self.assertEqual(self.path.read_bytes(), forged)
        self.assertEqual(self.identity.read_bytes(), identity)
        self.assertEqual(first_path.read_bytes(), first_state)
        self.assertEqual(first_path.with_name(cp.IDENTITY).read_bytes(), first_identity)
        self.path.write_bytes(initial)  # Undo test injection only.
        self.assertEqual(len(self.resume(1).pages), 1)
        self.assertEqual(len(cp.resume_execution(self.cfg, self.data, first, max_steps=0).pages), 2)

    def test_identity_stable_across_publication(self):
        self.start()
        before = self.identity.read_bytes(), self.identity.stat().st_ino
        self.resume(2)
        self.resume()
        self.publish()
        self.assertEqual((self.identity.read_bytes(), self.identity.stat().st_ino), before)

    def test_incomplete_initialization_preserved(self):
        uid = uuid.uuid4()
        with patch.object(uuid, "uuid4", return_value=uid):
            with patch.object(cp, "_save", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                self.start()
            identity = next(self.root.rglob(cp.IDENTITY))
            before = identity.read_bytes()
            with self.assertRaises(cp.CheckpointError):
                cp.resume_execution(self.cfg, self.data, str(uid))
            with self.assertRaises(FileExistsError):
                self.start()
            self.assertEqual(identity.read_bytes(), before)
            self.assertEqual(list(identity.parent.iterdir()), [identity])

    def test_identity_install_no_clobber(self):
        write = publication._atomic_write
        def collision(fd, name, data):
            write(fd, name, b"prior")
            write(fd, name, data)
        with patch.object(publication, "_atomic_write", collision), self.assertRaises(FileExistsError):
            self.start()
        self.assertEqual(next(self.root.rglob(cp.IDENTITY)).read_bytes(), b"prior")

    def test_missing_and_nonregular_identity(self):
        self.start()
        backup = self.root / "original"
        self.identity.rename(backup)
        with self.assertRaises(cp.CheckpointError):
            self.resume()
        self.identity.symlink_to(backup)
        with self.assertRaises(OSError):
            self.resume()
        self.identity.unlink()
        self.identity.mkdir()
        with self.assertRaises(publication.PublicationError):
            self.resume()

    def test_invalid_identity_fields(self):
        self.start()
        good = json.loads(self.identity.read_bytes())
        invalid = [b'{', b'[]', b'{"a":0,"a":1}', b'{}']
        for key, value in (("identity_version", 2), ("identity_version", True),
                           ("execution_id", str(uuid.uuid4())), ("input_sha256", "0"*64),
                           ("config_sha256", "0"*64), ("execution_token", None),
                           ("execution_token", "0"*64), ("execution_token", "short")):
            invalid.append(publication._canonical({**good, key: value}))
        for data in invalid:
            self.identity.write_bytes(data)
            with self.assertRaises(cp.CheckpointError):
                self.resume()
            self.assertEqual(self.identity.read_bytes(), data)

    def test_missing_state_token(self):
        self.start()
        self.mutate(lambda s: s.pop("execution_token"))
        with self.assertRaises(cp.CheckpointError):
            self.resume()

    def test_changed_identity_during_step(self):
        self.start()
        before = self.path.read_bytes()
        def change():
            self.identity.write_bytes(b"changed")
            return STAMP
        with self.assertRaises(cp.CheckpointError):
            cp.resume_execution(self.cfg, self.data, self.uid, clock=change)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.identity.read_bytes(), b"changed")

    def test_snapshot_detaches_mapping_links_and_pairs(self):
        pair = ["/media/23", "Original"]
        links = [pair]
        original = {A + "/": html(tuple(pair)), A + "/media/23": PDF}
        self.data = {**original, A + "/": OfflineResponse(200, "text/html", links)}
        self.start()
        self.assertEqual(self.state()["input_sha256"], cp.input_fingerprint(original))
        def change():
            pair[0] = "/other"
            links.clear()
            self.data.clear()
            return STAMP
        run = cp.resume_execution(self.cfg, self.data, self.uid, clock=change)
        self.assertTrue(run.documents[A + "/media/23"].confirmed)
        with self.assertRaises(cp.CheckpointError):
            self.resume()
        restored = cp.resume_execution(self.cfg, original, self.uid)
        self.assertEqual(serialize_inventory(restored), serialize_inventory(run))

    def test_invalid_fixture_values_rejected_before_creation(self):
        for value in (html(("/a", [])), html(["/b"]), replace(PDF, links="ab"),
                      replace(PDF, status=True), replace(PDF, filename=[]), {}):
            with self.assertRaises(TypeError):
                cp.start_execution(self.cfg, {A + "/": value})
        self.assertFalse((self.root / "output").exists())

    def test_matching_metrics_different_document_metadata(self):
        self.start()
        first = self.resume()
        self.publish()
        self.data[A + "/media/1"] = replace(PDF, filename="different.pdf")
        self.start()
        second = self.resume()
        self.assertEqual(metrics(first), metrics(second))
        with self.assertRaisesRegex(publication.PublicationError, "snapshot"):
            self.publish(reconcile=True)
        self.assertIsNone(self.state()["verified_snapshot_sha256"])

    def test_record_is_historical_only(self):
        self.start()
        self.resume()
        self.publish()
        artifact = self.cfg.output.directory / "pages.csv"
        artifact.write_bytes(b"modified")
        with self.assertRaises(publication.PublicationError):
            self.publish(reconcile=True)
        artifact.unlink()
        with self.assertRaises(publication.PublicationError):
            self.publish(reconcile=True)
        self.assertFalse(artifact.exists())

    def test_checkpoint_lock_precedes_publication(self):
        self.start()
        self.resume()
        write = publication._atomic_write
        def observe(fd, name, data):
            self.assertTrue(self.path.with_name(cp.LOCK).exists())
            self.assertTrue((self.root / "output" / publication.LOCK).exists())
            write(fd, name, data)
        with patch.object(publication, "_atomic_write", observe):
            self.publish()

    def test_validation_never_reinspects(self):
        self.start()
        self.resume()
        with patch.object(OfflineCrawler, "_inspect", side_effect=AssertionError), \
                patch.object(OfflineCrawler, "_navigate", side_effect=AssertionError):
            cp.resume_execution(self.cfg, self.data, self.uid, clock=lambda: self.fail("clock called"))
