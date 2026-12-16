# Phase 3 engineering notes

These notes distinguish reported pre-correction failures from reproducible
regression tests. Commit identifiers below refer to the earlier private
engineering repository. This distribution carries no private Git history.
The decisions in the [first ADR](adr/0001-configuration-architecture.md)
describe the original milestone, including work completed in later phases.

## Historical CSV compatibility in this distribution

The private test parsed the preserved browser source without executing it.
For this distribution, the ordered PageRow and DocumentRow fields and the literal
links header were extracted from that source into a fixed
[three-table specification](../tests/fixtures/historical-schema.json).
The [output test](../tests/test_outputs.py) compares both the declared columns
and serialized CSV headers to this independent specification. It needs no
legacy script, municipal rows or browser packages. The specification covers
names and ordering. It cannot establish downstream consumer compatibility.

The original product owner walkthrough used a pre-commit working version.
The committed engineering revision was verified separately. These checks
used fictional evidence. The performance figures below describe the original
offline engineering benchmark, independent of the curated test adaptation.

## Concurrent nested publication

**Failure and reproduction.** A child writer targeting `output/town/child`
could pause after inspecting its parent and before creating the child. A second
writer targeting `output/town` could publish into the empty parent. Creating
the child afterward added an unexpected entry to the published inventory,
invalidating its six-file contract. Destination-level coordination did not
protect the shared ancestor during the check and creation sequence.

**Resolution.** Commit `78c8a19` reserved internal names and strengthened
path checks. Commit `23262c1` coordinated cooperating writers with a root
reservation before destination traversal. In
[coordination tests](../tests/test_publication_coordination.py),
`test_reproduced_child_pauses_before_mkdir` starts a competing process at the
critical boundary. The competitor is refused, lock ownership survives and
the first inventory verifies. Reverse ordering, identical targets, existing
parents and unrelated targets are also covered. Unrelated publishers now
serialize. The lock cannot prevent hostile filesystem changes.

## Execution identity substitution

**Failure and reproduction.** With identical settings and fixtures, execution A
processed two pages while B had processed none. Copying A's state into B
failed the UUID check. Changing the copied UUID to B's and recomputing the
digest made B restore two pages. The identity and digest both lived in the
replaceable state, so the reconstructed evidence remained consistent.

**Resolution.** Commit `d664410` installs an independent `execution.json`
exclusively at initialization. Resume checks the execution token and identities
and rechecks the binding before replacement. In the
[checkpoint tests](../tests/test_checkpoints.py),
`test_reidentified_checkpoint_rejected` rejects both substitutions and
verifies independent progress after removing the injected test state.
Interrupted initialization is preserved for review. Anyone who can substitute
the destination token or rewrite both records can still fabricate a consistent
pair. This design provides no cryptographic authentication.

## Nested fixture mutability

**Failure and reproduction.** A caller supplied a list containing a mutable
href/label pair. Changing its href after constructing the crawler changed the
fingerprint of the crawler's evidence. The shallow mapping copy retained
nested references. Frozen dataclasses and tuple annotations did not enforce
deep immutability at runtime.

**Resolution.** Commit `7608f70` validates metadata, detaches ordered pairs
into immutable tuples and exposes a read-only mapping. Commit `d664410`
includes `test_snapshot_detaches_mapping_links_and_pairs` and
`test_invalid_fixture_values_rejected_before_creation` in the checkpoint
suite. Changing the original pair and clearing both the list and mapping
during processing leaves the accepted snapshot intact. Different evidence
on the next resume is rejected. Callers must keep input stable during copying.

## Synthetic offline checkpoint benchmark

The following single-run observations come from the accepted Phase 3C
engineering report. The environment was macOS 27.2.1 on arm64 running
Python 3.13.18 in the project virtual environment. The synthetic chain had
one HTML response per target, a next-page link except on the last page and
one successful PDF every fifth page. The clock was fixed. Measurements used
`time.perf_counter()`, local temporary storage and in-memory fixtures.

| Pages | PDFs | In memory (s) | With persistence (s) | Final state (bytes) | State writes | Cumulative state bytes | Restore (s) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 20 | 0.0018 | 0.0632 | 48,526 | 101 | 2,517,308 | 0.0030 |
| 1,000 | 200 | 0.0140 | 3.1026 | 484,848 | 1,001 | 243,037,415 | 0.0259 |
| 5,000 | 1,000 | 0.0699 | 77.3813 | 2,450,448 | 5,001 | 6,115,899,419 | 0.1367 |

Persistence includes initialization and resume to completion. Restore measures
a further zero-step resume. Inventory serialization matched across baseline,
persisted and restored runs. State counts include one initial write and one
per page. They exclude the separate identity installation, publication,
filesystem metadata and physical storage write amplification.

Final state grew roughly linearly. Rewriting all previous records after every
page made cumulative payload volume grow roughly quadratically for this
fixture. At 5,000 pages about 6.12 GB of serialized writes produced a 2.45 MB
state. These observations provide no production timing guarantee. Different
link densities, metadata sizes, storage and concurrent workloads can change
both cost and replay impact.

## Operational readiness backlog

The following work remains deferred. No live execution is authorized by these notes.

- Evaluate representative checkpoint workloads and replay costs. Configurable
  checkpoint frequency is a candidate for evaluation. Current persistence
  saves the initialized state and each completed page. See the
  [checkpoint guide](checkpoints.md) for recovery behavior.
- Provide a separate spreadsheet-safe production export and verify downstream
  compatibility with existing inventory consumers.
- Enforce network scope at browser level and authorize redirect destinations
  before requests. Process robots policy and stop on denial or challenges.
- Implement responsible pacing, request and data limits, ephemeral browser
  contexts and safe attachment handling.
- Obtain authorization for controlled live municipal validation after safeguards
  are in place. Review publication rights, ownership, licensing and security
  before release.

See [ADR 0002](adr/0002-inventory-and-checkpoints.md) for the accepted design.
