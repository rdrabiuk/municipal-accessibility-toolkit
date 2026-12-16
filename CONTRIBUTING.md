# Contributing to the offline toolkit

This curated candidate remains private. Distribution under the [MIT License](LICENSE)
is proposed, subject to ownership and publication-rights confirmation. Coordinate
with the product owner before submitting material. Confirm that you have
permission to contribute it under the intended terms and identify any third-party
notices or restrictions. No contribution agreement is assumed.

Municipal reviewers can describe a workflow, compare expected results with
the fictional demo or express interest in a future pilot through an existing
authorized project contact. Include the problem, intended users and desired
outcomes. Do not send live targets, access credentials or real inventories.
Interest in collaboration confers no authorization to crawl.

1. Follow the [clean setup](docs/installation.md). Use fictional `.example`
   hosts and supplied offline responses. Keep the historical crawler outside the distribution.
2. Describe the user need, proposed behavior and verification criteria. For a
   defect, include a minimal fictional reproduction and a regression test.
3. Keep the crawler CLI validation-only. Preserve the [inventory](docs/inventory-output.md)
   and [checkpoint](docs/checkpoints.md) contracts. Discuss schema, dependency
   or architecture changes before implementing them.
4. Run the demo and both documented test commands. Check diagnostics and
   previous-run preservation. Explain any changed golden evidence explicitly.
5. Review every staged file for private information. Keep local configurations,
   generated inventories, execution records and browser data out of commits.
   Use focused commits with summaries under 50 characters and explain the
   rationale and limitations in the body.

See [security guidance](SECURITY.md) for suspected exposures and the
[release checklist](docs/release-readiness.md) for unresolved decisions.
