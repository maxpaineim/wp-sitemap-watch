# Contributing

For a bug fix, start with a small test that fails on the current code. Use synthetic responses from `.test` hosts or a local loopback server. The tests must run offline without a WordPress installation.

Run both commands from the source directory:

```sh
python3.11 -m unittest discover -s tests -v
python3.11 -m examples.demo
```

Test both complete and incomplete scans. A child sitemap that returns HTTP 503 should never count as proof that a URL disappeared.

For any behavior change, include before and after reports using synthetic site data. Document changes to exit codes and report fields. If a change breaks compatibility, bump the schema version and explain how to handle existing SQLite histories. Keep claims about Google indexing out of sitemap results.

## Where to make changes

- `wordpress.py` reads REST pages and selects posts by UTC publication time.
- `sitemaps.py` follows sitemap indexes and matches URLs.
- `transport.py` handles read-only HTTP requests.
- `core.py` decides which posts to expect, classifies observations and saves reports in SQLite.
- `cli.py` parses arguments and formats output. Keep presentation logic here.

## Check a release locally

Use a dedicated environment with Python 3.11 or later and setuptools 77 or newer. From the project root, choose an output directory that doesn't exist yet:

```sh
python -m tools.release --build dist/candidate
```

Add new distribution files to the allowlist in `tools/release.py`. Keep the GitHub Actions workflow out of the packages.

A raw setuptools source archive can contain the local owner's name and group. The release script strips that metadata, checks the packaged files against the checkout and runs the tests against both the source archive and the wheel outside the checkout. It doesn't publish either package.

Distribute only the two files from a successful build. To check the metadata and file list of an existing source archive, run `python -m tools.release --check path/to/archive.tar.gz`. This check can't tell whether a file contains private information. Review the contents separately and keep site reports, databases and private notes out of the release.
