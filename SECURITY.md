# Security boundaries

The generalized toolkit processes fictional offline evidence. The historical
browser implementation is excluded. Never supply credentials, browser state, municipal records
or production inventories for an example or test.

Use trusted local storage and cooperating writers. Restrict access to output.
Git ignore rules do not protect local data. Preserve unexpected locks and
partial writes for investigation. Checkpoint tokens and hashes cannot
authenticate hostile edits. Use verified artifact bytes as described in the
[inventory contract](docs/inventory-output.md). Raw CSV values may be
interpreted as spreadsheet formulas. Use a text editor for review.

## Suspected exposure or defect

Stop the affected operation and preserve evidence privately. Do not post
credentials, real URLs with sensitive parameters, private paths, raw logs or
checkpoint records. Prepare a small fictional reproduction with the affected
version, expected behavior and observed impact. Coordinate privately with the
product owner through an already authorized project contact. If no such contact
is available, withhold sensitive details until a private route is established.

Do not open a public issue or pull request with vulnerability details. A
private reporting route and responsible contact must be approved before
publication. No response timetable or support commitment is offered.
See the [outstanding release decisions](docs/release-readiness.md).
