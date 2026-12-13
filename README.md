# WP Sitemap Watch

WP Sitemap Watch compares recent posts from the WordPress REST API with the URLs in your XML sitemaps. It flags duplicates and missing posts. Run it regularly with the same SQLite database to see when a URL first appeared and whether it later disappeared.

The results describe what your server returned. They don't tell you why a URL was missing or whether Google crawled or indexed it.

The CLI and Python API use only the Python standard library (3.11 or later). You don't need a WordPress plugin or an API key.

## Try it offline

From the source directory, run the demo and tests:

```sh
python3.11 -m examples.demo
python3.11 -m unittest discover -s tests -v
```

The demo starts a local HTTP server and runs the CLI four times against it. Follow `/feature` through the four checks:

```text
1. findings   exit=1  /feature: missing       {'excluded': 1, 'missing': 1, 'present': 1}
2. ok         exit=0  /feature: present       {'excluded': 1, 'present': 2}
3. incomplete exit=3  /feature: unknown       {'excluded': 1, 'unknown': 2}
4. findings   exit=1  /feature: disappeared   {'disappeared': 1, 'excluded': 1, 'present': 1}
```

On check three, the child sitemap returns HTTP 503. The monitor reports `unknown` and keeps the result from check two. On check four, the file loads but no longer lists `/feature`. Only then does the monitor report `disappeared`.

Run `python3.11 -m examples.demo --json` for all four reports. Each demo needs a fresh database. Use `--db new-demo.sqlite3` to choose a new file.

## Check a site

Replace both URLs with final URLs from a site you operate. Use the WordPress base before `/wp-json`, including any subdirectory, and a sitemap index or single XML sitemap. The CLI doesn't follow redirects.

```sh
python3.11 -m wp_sitemap_watch https://example.org \
  --sitemap https://example.org/sitemap_index.xml --db newsroom.sqlite3
```

By default, the CLI checks the past 24 hours and flags duplicates. It won't flag a missing post until you specify which posts belong in the sitemap.

This example expects all eligible posts from the past 48 hours except post 123. It allows 15 minutes for a new post to appear:

```sh
python3.11 -m wp_sitemap_watch https://example.org \
  --sitemap https://example.org/sitemap_index.xml --db newsroom.sqlite3 \
  --window-hours 48 --grace-minutes 15 --expect-all --exclude-id 123 --json
```

Repeat the command before posts age out of the window. Switching from observation to `--expect-all` starts a new history for newly expected posts.

For specific posts, replace `--expect-all` with one or more `--expect-id` flags. The time window still applies. Repeat `--exclude-id` or `--exclude-url` for exceptions. Exclusions take precedence.

The monitor excludes password-protected posts (`content.protected`) and posts with Yoast `robots.index=noindex` or a different Yoast canonical URL in the REST response. Review other rules before using `--expect-all`. The monitor doesn't inspect HTML directives, HTTP indexing headers or other plugins' settings.

To install a local wheel in a virtual environment, substitute its filename in `python -m pip install --no-index --no-deps path/to/package.whl`, then run `wp-sitemap-watch --help`. The demo and tests come with the source code, not the wheel.

## Read a report

`--json` writes one report to stdout. Check `outcome` before using the counts in `summary`. Exit code 0 can mean that no posts were expected.

| Exit | Outcome | Meaning |
| --- | --- | --- |
| 0 | `ok` | Complete scan with at least one expected post and no findings. Some posts may be `pending`. |
| 0 | `observed` | Complete scan with no expected posts and no duplicates. |
| 1 | `findings` | Missing or disappeared posts, or duplicate URLs anywhere in the ordinary sitemaps. |
| 2 | No report | Check stderr for argument, configuration, clock or database errors. |
| 3 | `incomplete` | Partial or ambiguous results. This overrides findings. |

For `incomplete`, inspect `errors` and `coverage` before retrying. A `network` error doesn't identify the cause. A longer `--timeout` may help with slow responses but can't guarantee a complete scan. Never combine partial scans to conclude that a URL was absent.

### Post status

| Status | Meaning |
| --- | --- |
| `present` | An ordinary sitemap lists the URL. |
| `pending` | The expected URL was absent, but the grace period hadn't expired at scan start. |
| `missing` | The grace period expired. No complete scan in this series has found the expected URL. |
| `disappeared` | A complete scan found the expected URL and a later complete scan did not. This takes precedence over the grace period. |
| `unassessed` | The URL was absent and no rule required it. |
| `excluded` | An exclusion applies. See `reason` for the rule and `observed` for the result. |
| `unknown` | An incomplete scan didn't find the URL. |

A partial scan can confirm a sighting. It can't confirm an absence or establish the earlier presence required for `disappeared`. Check `first_seen_coverage` to see whether the first scan that found the URL was complete. `observed: null` means unknown.

### Time to first sighting

WordPress publishes a post at 12:00 UTC. A complete scan starting at 12:04 misses it. At 12:09 the monitor receives a sitemap listing it. The report shows `delay_seconds: {"after": 240, "by": 540}`. The URL was visible by minute nine. The exact insertion time is unknown. More frequent checks can narrow the interval.

- `after` uses the start of the last complete scan that missed the URL before the first sighting. Without one, `after` is `null`.
- `by` uses `first_seen_at`, when the monitor received the first matching sitemap. Until then, both bounds are `null`.
- `last_absent_at` records when the last complete scan that missed the URL finished. Later absences update this timestamp without changing the original interval.

These estimates assume comparable responses. Caches, backdated posts, clock differences and changes during or between scans can obscure when a URL appeared, disappeared or returned.

## What a scan covers

The monitor reads `wp/v2/posts` with `status=publish` in ascending ID order, 100 posts per page by default. WordPress can filter by local date, so the request includes an extra day. `rest_total` includes that buffer. The final window uses `date_gmt` and includes both endpoints, ending at scan start in UTC.

The monitor follows nested sitemap indexes and reads gzip files. Only page locations count, not image or video locations. Duplicate checks include URLs outside the post window.

A filename like `news-sitemap.xml` doesn't determine the sitemap type. If every entry has a Google News element, the monitor records the sitemap in `coverage.news_skipped` and skips it. The comparison uses ordinary sitemaps without News markup. Mixed markup or a News-only scan yields `incomplete`.

URL matching ignores host case, fragments and trailing slashes, and normalizes UTF-8 path escaping. Scheme, path case and query strings still matter. The monitor keeps tracking parameters and treats `www` and non-`www` hosts separately.

### When history starts over

Keep the site and root sitemap URLs identical between runs. A post's history continues while its ID, original permalink, UTC publication time and eligibility match. A manual exclusion can break continuity even if a REST page fails.

A complete REST scan without the post ends its series, even if a sitemap fails. Unpublishing a post or letting it age out of the window won't trigger `disappeared`. Start a fresh database if you repurpose an endpoint.

### Limits

Each scan allows 1,000 REST pages, 1,000 sitemap documents, 50,000 entries per document and one million ordinary URL entries overall. Each response and each decompressed sitemap must fit in 50 MiB. `--timeout` applies to socket operations, not the whole scan. Check one site at a time, since the monitor holds the URL inventory in memory.

Exceeding a limit makes the scan incomplete. So do missing or inconsistent pagination headers, repeated post IDs, invalid records, failed requests, redirects and repeated child sitemap references. Child sitemaps must share the root sitemap's origin.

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

Use a dedicated SQLite connection without an active transaction. Each call saves its report to `runs` in one transaction, even for incomplete scans. Schema version 1 includes the configuration, UTC timestamps, REST counts, sitemap results, skipped News sitemaps, duplicate counts by source, errors and post histories.

Read the latest report with `SELECT report FROM runs ORDER BY sequence DESC LIMIT 1`. You manage scheduling and retention. The monitor never prunes the database. Keep the database and output private.

See [Contributing](CONTRIBUTING.md), [Security](SECURITY.md) and the [MIT license](LICENSE).
