"""Public, transport-independent checking API."""
import json
import sqlite3
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

from .transport import absolute, client
from .wordpress import publication, read_posts
from .sitemaps import key, read_maps


@dataclass(frozen=True)
class Config:
    site: str
    sitemap: str
    expect_all: bool = False
    grace_minutes: int = 15
    window_hours: int = 24
    per_page: int = 100
    expect_ids: tuple[int, ...] = ()
    exclude_ids: tuple[int, ...] = ()
    exclude_urls: tuple[str, ...] = ()
    timeout: float = 15.0

    def __post_init__(self):
        site, sitemap = absolute(self.site), absolute(self.sitemap)
        if site.query or site.fragment or sitemap.fragment:
            raise ValueError("Remove fragments and site query parameters")
        if not (1 <= self.per_page <= 100 and 1 <= self.window_hours <= 87600):
            raise ValueError("Use 1–100 posts per page and 1–87600 hours")
        if not (0 <= self.grace_minutes <= 5256000 and 0 < self.timeout <= 300):
            raise ValueError("Use 0–5256000 grace minutes and 0 < timeout <= 300 seconds")
        if any(n < 1 for n in (*self.expect_ids, *self.exclude_ids)):
            raise ValueError("Post IDs must be positive")
        for url in self.exclude_urls:
            absolute(url)


def stamp(value):
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def check(config: Config, db: sqlite3.Connection, *, fetch=None, clock=None) -> dict:
    """Read one site and append a JSON-compatible report to a dedicated connection."""
    fetch = fetch or client(config.timeout)
    clock = clock or (lambda: datetime.now(UTC))
    coverage = {}
    errors = []
    start = clock()
    posts = read_posts(config, fetch, start, coverage, errors)
    coverage["rest_complete"] = not errors
    links, received = read_maps(config, fetch, coverage, errors, clock)
    coverage["complete"] = not errors
    now = clock()
    if now < start or any(not start <= t <= now for t in received.values()):
        raise ValueError("Clock moved backwards during scan")
    return record(config, db, posts, links, received, start, now, coverage, errors)


def eligibility(post, config):
    if post["id"] in config.exclude_ids or key(post["link"]) in map(key, config.exclude_urls):
        return "excluded", "manual"
    if (post.get("content") or {}).get("protected"):
        return "excluded", "password_protected"
    seo = post.get("yoast_head_json") or {}
    if (seo.get("robots") or {}).get("index") == "noindex":
        return "excluded", "noindex"
    if seo.get("canonical") and key(seo["canonical"]) != key(post["link"]):
        return "excluded", "other_canonical"
    if config.expect_all or post["id"] in config.expect_ids:
        return "expected", "configured"
    return "unassessed", "no_policy"


def classify(post, found_at, start, now, config, previous, complete):
    seen = found_at is not None
    published = publication(post)
    age = (start - published).total_seconds()
    policy, reason = eligibility(post, config)
    prior = previous.get(post["id"], {})
    comparison = "same_series" if prior else "no_baseline"
    if prior and (prior["url"] != post["link"] or prior["published_at"] != stamp(published)):
        comparison, prior = "identity_changed", {}
    elif prior and prior["policy"] != policy:
        comparison, prior = "policy_changed", {}
    first = prior.get("first_seen_at")
    first_coverage = prior.get("first_seen_coverage")
    absent = prior.get("last_absent_at")
    absent_start = prior.get("last_absence_started_at")
    bounds = prior.get("delay_seconds", {"after": None, "by": None})
    baseline = prior.get("last_complete_status")
    if not complete and not seen:
        status, seen = "unknown", None
    elif seen:
        status = "present"
        if first is None:
            first = stamp(found_at)
            first_coverage = "complete" if complete else "incomplete"
            lower = None
            if absent_start:
                lower = (datetime.fromisoformat(absent_start) - published).total_seconds()
            bounds = {"after": lower, "by": (found_at - published).total_seconds()}
    else:
        absent_start, absent = stamp(start), stamp(now)
        if policy != "expected":
            status = policy
        elif baseline in ("present", "disappeared"):
            status = "disappeared"
        else:
            status = "pending" if age < config.grace_minutes * 60 else "missing"
    return {"id": post["id"], "url": post["link"], "published_at": stamp(published),
            "policy": policy, "reason": reason, "observed": seen, "comparison": comparison,
            "status": "excluded" if policy == "excluded" else status,
            "first_seen_at": first, "first_seen_coverage": first_coverage,
            "last_absent_at": absent,
            "last_absence_started_at": absent_start,
            "last_complete_status": status if complete else baseline, "delay_seconds": bounds}


def policy_continued(post, intervening):
    """Check configurations from newer runs that missed this REST row."""
    if not intervening:
        return True
    if post["policy"] == "excluded" and post["reason"] != "manual":
        return True  # A configuration change cannot override a REST exclusion.
    url = key(post["url"])
    for rules in intervening:
        if post["id"] in rules["exclude_ids"] or url in rules["exclude_urls"]:
            policy = "excluded"
        elif rules["expect_all"] or post["id"] in rules["expect_ids"]:
            policy = "expected"
        else:
            policy = "unassessed"
        if policy != post["policy"]:
            return False
    return True


def record(config, db, posts, links, received, start, now, coverage, errors):
    scope = json.dumps([config.site, config.sitemap])
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS runs (sequence INTEGER PRIMARY KEY, "
                   "scope TEXT NOT NULL, report TEXT NOT NULL)")
        db.execute("CREATE INDEX IF NOT EXISTS runs_scope ON runs(scope, sequence)")
        previous = {}
        intervening = []
        history = db.execute("SELECT report FROM runs WHERE scope=? ORDER BY sequence DESC", (scope,))
        for (payload,) in history:
            run = json.loads(payload)
            if datetime.fromisoformat(run["checked_at"]) > start:
                raise ValueError("Scan overlaps a newer report; check the clock and retry")
            for post in run["posts"]:
                if post["id"] in previous:
                    continue
                previous[post["id"]] = post if policy_continued(post, intervening) else {}
            if run["coverage"].get("rest_complete", run["coverage"]["complete"]):
                break
            rules = run["config"]
            intervening.append({"expect_all": rules["expect_all"],
                                "expect_ids": set(rules["expect_ids"]),
                                "exclude_ids": set(rules["exclude_ids"]),
                                "exclude_urls": set(map(key, rules["exclude_urls"]))})
        history.close()
        rows = []
        for post in posts:
            sources = links.get(key(post["link"]), {})
            found = min((received[s] for s in sources), default=None)
            row = classify(post, found, start, now, config, previous, not errors)
            row["sources"] = dict(sources)
            rows.append(row)
        duplicates = [{"url": url, "count": counts.total(), "sources": dict(counts)}
                      for url, counts in sorted(links.items()) if counts.total() > 1]
        issues = duplicates or any(p["status"] in ("missing", "disappeared") for p in rows)
        report = {"outcome": "findings" if issues else "ok", "posts": rows,
                  "started_at": stamp(start), "checked_at": stamp(now), "coverage": coverage, "duplicates": duplicates}
        report.update(schema_version=1, config=asdict(config), errors=errors,
                      summary=dict(Counter(p["status"] for p in rows)))
        if errors:
            report["outcome"] = "incomplete"
        elif not issues and not any(p["policy"] == "expected" for p in rows):
            report["outcome"] = "observed"
        db.execute("INSERT INTO runs(scope, report) VALUES (?, ?)", (scope, json.dumps(report)))
    return report