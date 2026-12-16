# 0001. Municipal crawler configuration architecture

**Accepted by the product owner** · 2026-12-16

## Context

The historical Huntington implementation mixes site identity, CMS routes,
browser access, inventory generation and checkpoint handling. Generalization
must preserve that source byte-for-byte and permit offline testing with
fictional municipalities. The first milestone covers only configuration.

## Decisions and alternatives

| Decision | Choice and rationale | Alternative considered |
| --- | --- | --- |
| ADR-01 | Versioned UTF-8 JSON, strict standard-library validation and frozen typed records keep installation small and catch typos early. | YAML or third-party validation frameworks introduce dependencies. |
| ADR-02 | Preserve authorized host identity and meaningful URL differences. Exact seed hosts prevent implicit scope expansion. | Global canonical-host rewriting can change destinations. |
| ADR-03 | JSON owns settings. A future CLI selects the file, validation mode and resume. | Duplicate CLI overrides require precedence rules. |
| ADR-04 | Literal segment prefixes support extensionless routes with predictable boundaries. | Arbitrary regexes add complexity for users and testing. |
| ADR-05 | Retain historical CSV names, headers, order and encoding. Require HTTP 200 and recognized MIME for confirmation and count distinct source URLs separately from relationships. | Retaining historical calculations can inflate totals. |
| ADR-06 | Future browser contexts are ephemeral. Stop on denial or challenges. | Persistent profiles and manual challenge workflows risk retaining session data. |
| ADR-07 | Require finite positive page and document limits and a shared minimum delay. | An unlimited run or page-only cap leaves document requests unbounded. |
| ADR-08 | Future checkpoints require version, configuration identity and scope checks. Reject historical state. | Implicit migration risks restoring unauthorized targets. |
| ADR-09 | Separate offline configuration from live readiness. Require browser request and redirect controls, robots handling, denial stopping, pacing and attachment safeguards before live use. | Enabling live execution with only seed validation leaves subsequent requests uncontrolled. |
| ADR-10 | Publish fictional reserved .example configurations. Defer Huntington configuration pending review. | Operational examples can disclose private details or encourage unintended requests. |

## Consequences and implementation status

Phase 1 implements the [configuration contract](../configuration.md), example,
artifact exclusions and offline tests. Output paths are anchored below the
repository's output directory for predictable resolution. This constrains
deployment locations and requires a future writer to recheck filesystem safety.
Strict field checking means new options require deliberate loader changes.

Seed validation covers only initial inputs. Discovery, runtime enforcement of
limits, browser policy, CSV corrections, checkpoint handling and CLI integration
remain future work in a separate generalized implementation. The historical
script retains its original behavior. Git ignore rules reduce accidental staging
and provide no access control for local files.
