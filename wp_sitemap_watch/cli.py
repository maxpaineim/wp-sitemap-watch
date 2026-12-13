"""Command-line interface. Keep stdout machine-readable in JSON mode."""
import argparse
import json
import sqlite3
import sys
from contextlib import closing

from . import Config, __version__, check


def parser():
    p = argparse.ArgumentParser(prog="wp-sitemap-watch", description=
        "Compare public WordPress posts with an ordinary XML sitemap. No indexing claims.")
    p.add_argument("--version", action="version", version="%(prog)s " + __version__)
    p.add_argument("site", help="WordPress base URL, including any installation subdirectory")
    p.add_argument("--sitemap", required=True, help="Absolute URL of the ordinary XML index or URL set")
    p.add_argument("--db", default="watch.sqlite3", help="Dedicated SQLite history (default: watch.sqlite3)")
    p.add_argument("--window-hours", type=int, default=24, help="Look back this many hours (default: 24)")
    p.add_argument("--grace-minutes", type=int, default=15, help="Wait before flagging absence (default: 15)")
    p.add_argument("--timeout", type=float, default=15, help="Socket timeout in seconds (default: 15)")
    p.add_argument("--per-page", type=int, default=100, help="REST page size (1–100, default: 100)")
    p.add_argument("--expect-all", action="store_true", help="Expect every non-excluded post in the window")
    for flag, kind, help_text in [("expect-id", int, "Expect this post"),
                                  ("exclude-id", int, "Exclude this post"),
                                  ("exclude-url", str, "Exclude this absolute URL")]:
        p.add_argument("--" + flag, type=kind, action="append", default=[],
                       dest=flag.replace("-", "_") + "s", help=help_text + " (repeatable)")
    p.add_argument("--json", action="store_true", help="Print the full JSON report")
    return p


def human(report):
    cov = report["coverage"]
    yield (f"{report['outcome'].upper()}  {report['checked_at']}  "
           f"REST pages: {cov['rest_pages_read']}  maps: {cov['maps_read']}  "
           f"unique URLs: {cov['unique_urls']}")
    for row in report["posts"]:
        bounds = row["delay_seconds"]
        note = row["reason"]
        if bounds["by"] is not None:
            lower = "?" if bounds["after"] is None else f"{bounds['after']:.1f}"
            note += f"; first sighting ({lower}, {bounds['by']:.1f}] s from publication"
        yield f"{row['status']:13} {row['url']}  [{note}]"
    for duplicate in report["duplicates"]:
        yield f"duplicate     {duplicate['url']}  [{duplicate['count']} occurrences]"
    for error in report["errors"]:
        yield f"incomplete    {error['source']} {error.get('page', '')} {error['code']}"


def main(argv=None):
    args = vars(parser().parse_args(argv))
    database = args.pop("db")
    use_json = args.pop("json")
    try:
        config = Config(**args)
        with closing(sqlite3.connect(database)) as db:
            report = check(config, db)
    except (ValueError, sqlite3.Error, OSError) as exc:
        message = str(exc) if isinstance(exc, ValueError) else "Cannot read or write history"
        print("wp-sitemap-watch: " + message, file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True) if use_json else "\n".join(human(report)))
    return {"ok": 0, "observed": 0, "findings": 1, "incomplete": 3}[report["outcome"]]
