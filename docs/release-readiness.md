# Offline release preparation checklist

Scope: private evaluation of the generalized offline application. Public release,
licensing and live municipal operation require separate decisions.

## Original Phase 4 offline verification

This record describes the private engineering baseline. The original crawler
and repository history are excluded from the curated distribution. See the
[compatibility test rationale](engineering-notes.md) for the test adjustment.

- [x] Reproduce the [installation](installation.md) in a clean extraction with a fresh
  Python 3.13.18 environment without pip or third-party packages.
- [x] Validate the example, run the [demo](offline-demo.md) twice and verify retained
  inventories, distinct destinations and stable CSV and summary bytes.
- [x] Exercise failure diagnostics, existing output preservation and lock refusal.
- [x] Review plain-text progress, reading order, standard output redirection and
  separate diagnostics. Formal accessibility and assistive-technology testing remain unperformed.
- [x] Run standard, isolated and Python socket-audited regression suites. Check
  documented examples, relative links and the historical crawler checksum.
- [x] Review tracked paths, reachable Git identities, privacy indicators and
  dependency boundaries. This limited review cannot certify absence of secrets.

## Decisions required before public distribution

- [ ] Determine who owns the historical implementation, new code, documentation
  and supporting materials. Resolve any employment, municipal or third-party rights.
- [ ] Confirm permission for attribution, the Huntington case study, aggregate
  results and historical schema specification. Keep legacy source excluded.
- [ ] Confirm rights to distribute under the proposed [MIT License](../LICENSE)
  and approve the copyright notice and any third-party attribution.
- [ ] Approve a private security reporting channel and any pilot contact process.
- [ ] Review full publication history, author visibility, old copies and recovery
  bundles, release contents, security reporting arrangements and repository settings.
  Keep private artifacts and recovery references out of publication.
- [ ] Approve the exact release revision, intended audience and visibility.
  Repeat clean verification against that revision before distribution.

## Additional requirements before operational use

- [ ] Evaluate checkpoint write volume and replay cost on representative workloads.
  Configurable frequency is a candidate improvement, currently unimplemented.
- [ ] Provide spreadsheet-safe exports and verify downstream consumer compatibility.
- [ ] Enforce browser-level request scope, pre-request redirect authorization,
  robots policy and stopping on access denial or challenges.
- [ ] Implement responsible pacing, request and data limits, ephemeral browser
  contexts and safe attachment handling.
- [ ] Obtain explicit authorization for controlled live municipal validation
  after safeguards are reviewed.

See [engineering notes](engineering-notes.md) for synthetic measurements and
the [architecture decisions](adr/0002-inventory-and-checkpoints.md) for current limits.
