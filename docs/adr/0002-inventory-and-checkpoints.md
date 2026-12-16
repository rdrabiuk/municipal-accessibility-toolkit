# 0002. Offline inventory publication and checkpoints

**Accepted for Phase 3.** This record supplements [ADR 0001](0001-configuration-architecture.md),
which describes the earlier configuration milestone. The historical source
and configuration schema remain unchanged.

## Context

Consumers need stable historical tables and accurate counts when several
anchors lead to the same resource. A restart must preserve discovery order,
evidence and consumed budgets. A reader needs to distinguish a complete
publication from a partial write. The current execution model is offline with
trusted local storage and cooperating processes.

## Decisions and alternatives

| Decision | Rationale and trade-off |
| --- | --- |
| Specify three historical CSV schemas explicitly and add companion provenance. | Deriving fields from dataclasses risks schema drift. Adding effective URLs to legacy rows would change headers. Separate provenance requires a join by role and requested URL but preserves aliases. |
| Count candidates, inspected resources and HTTP/MIME confirmations separately. | Suffix-based confirmation inflates totals. Reusing direct response evidence consumes the shared inspection budget without a second lookup. Limits reached and work deferred are separate observations. |
| Keep synthetic seed references and distinguish pairs, labeled relationships and actual linked pages. | Removing self-references would lose discovery evidence. Counting every label as a source would overstate remediation locations. |
| Serialize raw evidence deterministically. | Spreadsheet-oriented escaping would change canonical values. Separate spreadsheet-safe delivery is required before production use. |
| Publish to a fresh empty directory using synchronized, same-directory hard links. | Direct truncation or rename over an existing name can destroy evidence. Atomic no-clobber installation per file requires local filesystem support and can leave incomplete directories. |
| Coordinate at the output root before traversing destinations. | Destination-only reservations allow conflicting parent and child publications. The exclusive root lock also serializes unrelated publishers. |
| Install a manifest last and consume verified bytes. | Existence alone cannot establish consistency. Hashes, schema, counts and evidence checks support verification across six files without a multi-file transaction. No publisher authentication is implied. |
| Reserve a separate checkpoint tree grouped by configuration hash and explicit execution UUID. | Selecting the newest checkpoint can combine independent runs. Per-execution locks allow independent progress. Acquire the execution lock before the publication lock. Preserve abandoned reservations. |
| Create an independent identity record once and bind state to its random token. | A UUID inside rehashable state alone allowed substitution. The additional file introduces an incomplete-initialization case and depends on trusted local storage. |
| Copy and validate immutable offline evidence before use. | A shallow mapping copy retains mutable anchor values. Preserving anchor order makes discovery reproducible at the cost of snapshot memory. |
| Require compatible version 1 records, exact identities, canonical validation and consistent reconstructed evidence. | Best-effort migration or digest-only checks could accept out-of-scope work. Historical checkpoints are rejected. Restoration requires the original evidence. |
| Save a full snapshot after initialization and each complete page. | Mid-page saves could lose remaining discoveries. Atomic replacement of owned state permits replay of an interrupted unit. Repeated full writes become expensive as inventories grow. |
| Separate terminal execution from publication and allow explicit reconciliation only. | An interruption can leave a valid inventory without recorded publication status. Verify matching snapshot and artifacts before recording it. Automatic retries, overwrites and repairs could damage evidence. |
| Retain offline-only execution. | The CLI validates configuration. Fixture-based tests provide reproducible evidence without live requests. Live authorization and network safeguards remain outstanding. |

## Consequences

Use the [inventory contract](../inventory-output.md) and
[checkpoint guide](../checkpoints.md) together. A valid snapshot does not
establish crash durability, municipal coverage, file integrity beyond the
recorded response evidence, or accessibility compliance. The
[engineering notes](../engineering-notes.md) record the regression evidence,
measured persistence costs and outstanding readiness work.
