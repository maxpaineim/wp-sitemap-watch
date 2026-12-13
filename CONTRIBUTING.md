# Contributing

Start with a small failing fixture that reproduces one behavior. Run `python3.11 -m unittest discover -s tests -v` and `python3.11 -m examples.demo` from the source root. Tests must run offline; use `.test` hosts with injected responses or loopback, never an external WordPress site.

- `wordpress.py` owns pagination and UTC window selection; `sitemaps.py` owns XML traversal and matching.
- `transport.py` handles read-only HTTP. `core.py` owns eligibility, evidence and transactional history. Keep CLI formatting out of the core.
- Include before/after reports for behavior changes, with URLs and site data replaced by synthetic fixtures. Cover both full and incomplete scans. Do not equate a sitemap observation with indexing.
- Document changes to exit codes or report fields. Breaking changes need a schema version change and a history compatibility plan.

## Local release checks

Use Python 3.11+ with setuptools 77 or newer in a dedicated build environment. From the project root run `python -m tools.release --build dist/candidate` with a **new** output directory. The command copies only files listed in `tools/release.py`, removes owner metadata from the source archive, compares packaged code with the checkout, then tests both packages outside the checkout. It does not publish. Update the manifest when adding files. The GitHub Actions workflow is repository-only.

Only distribute the two files in the verified output directory. A raw setuptools source archive can include workstation owner information. To check an existing source archive, use `python -m tools.release --check path/to/archive.tar.gz`. The check covers archive metadata and file selection, not the suitability of file contents. Review changes for private data separately. Do not include run databases, site reports or private project notes.
