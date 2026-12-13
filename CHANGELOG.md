# Changelog

## 0.1.1 (alpha, 2026-12-13)

- Check for changes to inclusion and exclusion rules even when a REST page fails. Report REST coverage separately in `coverage.rest_complete`.
- Identify Google News sitemaps by their XML markup instead of their filenames.
- Mark scans incomplete for malformed sitemap entries, invalid REST policy metadata or invalid Unicode in URLs. Reject repeated child sitemap references without counting their URLs twice.
- Strip local owner and group information from source archives built with `tools.release`.
- Add local checks for the source archive and wheel, and run offline tests in GitHub Actions.

## 0.1.0 (initial local alpha)

- Compare recent public WordPress posts with ordinary XML sitemaps. Let users specify which posts should appear and which to exclude.
- Save first sighting intervals, confirmed absences, later disappearances and duplicate URL locations in SQLite.
- Report failed or ambiguous scans as incomplete so they can't establish that a URL is missing.
- Include a CLI, a Python API, versioned JSON reports and an offline demo that runs against a local HTTP server.
