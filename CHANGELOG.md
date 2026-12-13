# Changelog

## 0.1.1 — Unreleased

- Strip local owner metadata from the release source archive.
- Add local release checks and an offline test workflow.
- Respect breaks in post eligibility during partial checks and record REST completeness separately.
- Inspect News markup instead of filenames. Reject malformed entries and repeated map references without inflating duplicates.
- Treat malformed REST policy metadata or invalid Unicode in URLs as incomplete evidence.

## 0.1.0 — Initial local alpha

- Compare recent public WordPress posts with ordinary XML sitemaps using an explicit expectation policy.
- Record sighting intervals, confirmed absences, later losses and duplicate locations in local SQLite history.
- Provide a Python API, CLI, versioned JSON reports and a repeatable loopback demo.
- Keep failed or ambiguous scans separate from complete observations.
