"""Read public post metadata; apply the exact time window in UTC."""
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from .transport import absolute, error_code


def publication(post):
    value = datetime.fromisoformat(post["date_gmt"])
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def validate(item):
    if not isinstance(item, dict) or item.get("status") != "publish":
        raise ValueError
    if type(item["id"]) is not int or item["id"] <= 0 or "T" not in item["date_gmt"]:
        raise ValueError
    absolute(item["link"])
    content = item.get("content", {})
    seo = item.get("yoast_head_json", {})
    if not isinstance(content, dict) or not isinstance(seo, dict):
        raise ValueError
    if "protected" in content and not isinstance(content["protected"], bool):
        raise ValueError
    robots = seo.get("robots", {})
    if not isinstance(robots, dict):
        raise ValueError
    if "index" in robots and robots["index"] not in ("index", "noindex"):
        raise ValueError
    if "canonical" in seo:
        absolute(seo["canonical"])
    return publication(item)


def read_posts(config, fetch, start, coverage, errors):
    cutoff = start - timedelta(hours=config.window_hours)
    # WP date queries can use site-local post_date. Overfetch across time zones.
    after = (cutoff - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    params = {"after": after, "per_page": config.per_page, "status": "publish",
              "orderby": "id", "order": "asc",
              "_fields": "id,link,status,date_gmt,content.protected,yoast_head_json.robots,yoast_head_json.canonical"}
    coverage.update(rest_pages_read=0, rest_pages_expected=None, rest_total=None)
    page = pages = 1
    ids = set()
    posts = []
    while page <= pages:
        query = urlencode(dict(params, page=page))
        try:
            headers, body = fetch(config.site.rstrip("/") + "/wp-json/wp/v2/posts?" + query)
            total = int(headers["x-wp-total"])
            reported = int(headers["x-wp-totalpages"])
            if total < 0 or reported != (total + config.per_page - 1) // config.per_page:
                raise ValueError
            if page == 1:
                if reported > 1000:
                    raise ValueError
                pages = reported
                coverage.update(rest_pages_expected=reported, rest_total=total)
            elif reported != pages or total != coverage["rest_total"]:
                raise ValueError
            items = json.loads(body)
            expected = min(config.per_page, total - (page - 1) * config.per_page)
            if not isinstance(items, list) or len(items) != expected:
                raise ValueError
            validated = [(item, validate(item)) for item in items]
            page_ids = {item["id"] for item in items}
            if len(page_ids) != len(items) or ids.intersection(page_ids):
                raise ValueError
            ids.update(page_ids)
            posts.extend(item for item, date in validated if cutoff <= date <= start)
            coverage["rest_pages_read"] += 1
        except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
            code = error_code(exc, "invalid_rest_page")
            errors.append({"source": "rest", "page": page, "code": code})
        page += 1
    coverage["rest_unique_read"] = len(ids)
    return posts