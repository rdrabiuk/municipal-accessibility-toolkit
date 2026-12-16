# Municipal Accessibility Toolkit release readiness

The product owner confirmed the right to distribute the curated software,
documentation and historical aggregate results. The offline distribution and
any future live municipal operation have separate requirements.

## Completed publication decisions and repository preparation

- [x] Approve the [MIT License](../LICENSE) and Copyright (c) 2026 Robert A. Drabiuk.
- [x] Approve the Huntington case study, aggregate results and limitations,
  professional attribution and AI-assisted software engineering disclosure.
- [x] Establish an independent GitHub history. Exclude the legacy browser
  crawler, operational inventories, browser data and private recovery materials.
  Retain the [historical CSV compatibility specification](engineering-notes.md).
- [x] Configure the description, ten topics, Issues and Discussions.
- [x] Configure read-only [GitHub Actions verification](../.github/workflows/offline.yml)
  with pinned actions and no inventory uploads.
- [x] Verify configuration, all 209 tests and the fictional demo locally on
  macOS Apple Silicon with Python 3.13.18 and on GitHub-hosted Linux x86-64
  with Python 3.13.18 and macOS arm64 with Python 3.13.17.
  See [installation and compatibility](installation.md).

## Engineering verification record

The following checks were performed during the earlier private engineering
initiative. The curated distribution retains the offline behavior and replaces
the original source-dependent schema test.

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

## Public launch

- [x] Publish the approved curated revision while keeping the engineering
  repository and its history private.
- [x] Enable GitHub private vulnerability reporting, verify the reporting
  link and update [security guidance](../SECURITY.md).
- [x] Check the public README, workflow badge, license, Issues, Discussions
  and anonymous clone. Run the documented clean installation, tests and demo.
- [x] Obtain approval for the initial offline release, subject to successful
  verification of the final revision on Linux and macOS.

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
