# WP Sitemap Watch

**How long after publication does a WordPress story show up in your XML sitemap? Does it stay there?**

WP Sitemap Watch compares the public WordPress posts feed with every ordinary URL set under a specified sitemap. Run it again against the same SQLite file to narrow the observation window and detect stories that disappear. No plugin, API key, telemetry, or runtime dependency outside Python’s standard library.

This measures **what your server returned**, not Google crawling or indexing. A missing URL is a finding against your policy, not a diagnosis of the cause.

## Try it offline

Use Python 3.11 or later. From the unpacked source directory:

```sh
python3.11 -m examples.demo
python3.11 -m unittest discover -s tests -v
```

The demo starts a loopback-only HTTP fixture, launches four separate CLI processes, then stops the fixture. Follow one story across the four checks:

```text
1. findings   exit=1  /feature: missing       {'excluded': 1, 'missing': 1, 'present': 1}
2. ok         exit=0  /feature: present       {'excluded': 1, 'present': 2}
3. incomplete exit=3  /feature: unknown       {'excluded': 1, 'unknown': 2}
4. findings   exit=1  /feature: disappeared   {'disappeared': 1, 'excluded': 1, 'present': 1}
```

On the third check the child sitemap returns HTTP 503. The monitor keeps the last confirmed sighting and waits for complete evidence before reporting a loss. `python3.11 -m examples.demo --json` prints the actual reports. Each demo creates a fresh database; use `--db new-demo.sqlite3` to choose its path.

## Check one site

Start with observation only. Replace both example URLs with the final, non-redirecting URLs of a site you operate. The site argument is the base before `/wp-json`, including any subdirectory.

```sh
python3.11 -m wp_sitemap_watch https://example.org \
  --sitemap https://example.org/sitemap_index.xml --db newsroom.sqlite3
```

Then specify which posts **should** appear. For a publication that includes standard posts by default but deliberately excludes one:

```sh
python3.11 -m wp_sitemap_watch https://example.org \
  --sitemap https://example.org/sitemap_index.xml --db newsroom.sqlite3 \
  --window-hours 48 --grace-minutes 15 --expect-all --exclude-id 123 --json
```

Repeat the same command to build a series. Keep the window long enough for the next check. To check only particular posts, replace `--expect-all` with one or more `--expect-id` flags. This does not fetch posts outside the window. Repeat `--exclude-url` or `--exclude-id` for known exceptions. Exclusions win. Public `content.protected`, Yoast `robots.index=noindex` and a different Yoast canonical are also exclusions when supplied in REST. Other plugin rules, HTML directives and HTTP headers are not inferred. Review your site’s policy before using `--expect-all`.

For a console command, install the local wheel in your own virtual environment with `python -m pip install --no-index --no-deps path/to/package.whl` (substitute the actual filename), then run `wp-sitemap-watch --help`. No package registry is needed. The demo and tests are in the source archive, not the wheel.

## Read a result

Suppose WordPress reports publication at 12:00 UTC. A complete check starting at 12:04 does not find the URL. At 12:09 a child map contains it. The report shows `delay_seconds: {"after": 240, "by": 540}`. The first sighting took nine minutes; **the insertion time is unknown**. With no preceding full absence, `after` is `null`. With no sighting, both bounds are `null`.

These are sampling bounds, not proof of continuous absence. They assume comparable responses and no unobserved removal/reinsertion. Server caches, WordPress backdating, clock skew and changes during a multi-request scan can affect results. The lower bound uses the **start** of the last negative scan; `last_absent_at` is its completion time. `first_seen_at` uses receipt of the earliest matching map. Later losses update absence evidence without rewriting the initial interval.

| Post status | Interpretation |
| --- | --- |
| `present` | Found in at least one successfully read ordinary map. |
| `pending` | Expected, absent, still inside grace at scan start. |
| `missing` | Expected, absent at or beyond grace, no comparable complete presence baseline. |
| `disappeared` | Expected and now absent after complete presence. Persists until seen again or the series breaks. |
| `unassessed` | Absent with no expectation set. |
| `excluded` | A known exception. See `reason` and `observed` separately. |
| `unknown` | Insufficient coverage to say that the URL was absent. |

`--json` writes one report to stdout. Check `outcome` before reading the status counts in `summary`:

| Exit | Outcome | Meaning |
| --- | --- | --- |
| 0 | `ok` | Complete, expected posts in scope, no actionable findings. May include pending posts. |
| 0 | `observed` | Complete, no expected posts in scope and no duplicates. Not a policy pass. |
| 1 | `findings` | Missing or disappeared posts, or duplicate URLs anywhere in the inventory. |
| 2 | No report | Invalid invocation, configuration, clock conflict or local database error. See stderr. |
| 3 | `incomplete` | An input failed or was ambiguous. Overrides findings. Check `errors` and `coverage`. |

Schema version 1 includes configuration, UTC scan times, REST counts, per-map evidence, skipped News maps, duplicates with source counts, errors and individual post histories. Positive sightings during partial scans are labeled by `first_seen_coverage`; they do not establish a disappearance baseline. A partial scan never advances a confirmed absence. `observed: null` means unknown, not false.

## What gets compared

If `outcome` is `incomplete`, inspect `errors` before repeating the check. A `network` error does not identify the cause. A longer socket timeout can help with slow responses, but cannot guarantee a complete scan. Do not combine partial inventories from different scans into one negative result.

- Public `wp/v2/posts` with `status=publish`, ascending ID order, 100 per page by default. The query includes a one-day buffer for site-local date filtering. The exact inclusive window uses `date_gmt` and scan start in UTC. `rest_total` includes the buffer. Missing or inconsistent pagination headers, repeated IDs, invalid records and failed pages make coverage incomplete.
- The supplied XML index or URL set, recursively, including gzip. Only direct page locations count, not image/video locations. A filename such as `news-sitemap.xml` does not determine the type. URL sets where every entry carries a Google News element are recorded separately and excluded from ordinary coverage. Mixed News markup makes the scan incomplete. A News-only input cannot pass.
- URL matching folds host case, removes fragments and trailing slashes, and normalizes UTF-8 path escaping. Scheme, path case and query string remain significant. No redirect guessing, tracking-parameter stripping or `www` merging.
- History is keyed by the exact site and root sitemap. Post ID, raw permalink, UTC publication time and effective eligibility must still match. A complete REST inventory without the post ends its series, even if XML fails. A manual exclusion can break continuity even if a REST page fails. Unpublishing or leaving the window is not a disappearance. Use a fresh database if you repurpose an endpoint or change the inventory it represents.
- Limits: 1,000 REST pages, 1,000 sitemap documents, 50,000 entries per document, one million URL entries in total, 50 MiB per response and per inflated map. Limits, repeated child references, redirects and off-origin child maps fail closed. `--timeout` is a per-socket timeout, not a total run deadline. Process one site at a time; large inventories require memory.

## Python API

```python
from contextlib import closing
import sqlite3
from wp_sitemap_watch import Config, check

config = Config("https://example.org", "https://example.org/wp-sitemap.xml", expect_ids=(42,))
with closing(sqlite3.connect("watch.sqlite3")) as db:
    report = check(config, db)
print(report["outcome"], report["summary"])
```

Use a dedicated SQLite connection without an active transaction. Each completed invocation appends a report, including incomplete reports, to `runs` in a single transaction. Read saved JSON with `SELECT report FROM runs ORDER BY sequence DESC LIMIT 1`. No automatic pruning or scheduler. Treat the database and output as private site data.

See [Contributing](CONTRIBUTING.md), [Security](SECURITY.md) and the [MIT license](LICENSE).
