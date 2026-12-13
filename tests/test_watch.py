"""End-to-end behavior using deterministic, in-process HTTP responses."""
import json
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

SITE = "https://example.test"
MAP = SITE + "/sitemap.xml"
STORY = SITE + "/story/"
START = datetime(2026, 1, 2, 12, tzinfo=timezone.utc)


def post(number=1, link=STORY, **fields):
    return dict(id=number, link=link, status="publish", date_gmt="2026-01-02T12:00:00",
                content={"protected": False}, **fields)


def xml(*links, index=False):
    root, item = ("sitemapindex", "sitemap") if index else ("urlset", "url")
    rows = "".join(f"<{item}><loc>{link}</loc></{item}>" for link in links)
    return f'<{root} xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{rows}</{root}>'.encode()


class Watch(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.pages = [[post()]]
        self.maps = {MAP: xml(STORY)}
        self.requests = []

    def fetch(self, url):
        self.requests.append(url)
        parts = urlsplit(url)
        if parts.path == "/wp-json/wp/v2/posts":
            query = parse_qs(parts.query)
            page = int(query["page"][0])
            return ({"x-wp-totalpages": str(len(self.pages) if any(self.pages) else 0),
                     "x-wp-total": str(sum(map(len, self.pages)))},
                    json.dumps(self.pages[page - 1]).encode())
        return {}, self.maps[url]

    def scan(self, minutes=10, **options):
        from wp_sitemap_watch import Config, check
        now = START + timedelta(minutes=minutes)
        options.setdefault("expect_all", True)
        return check(Config(SITE, MAP, **options), self.db, fetch=self.fetch, clock=lambda: now)

    def test_first_sighting_is_an_upper_bound_not_an_insertion_time(self):
        report = self.scan()
        self.assertEqual(report["outcome"], "ok")
        row, = report["posts"]
        self.assertEqual(row["status"], "present")
        self.assertEqual(row["first_seen_at"], "2026-01-02T12:10:00Z")
        self.assertEqual(row["delay_seconds"], {"after": None, "by": 600})

    def test_full_history_grace_then_missing_then_seen_then_lost_then_restored(self):
        self.maps[MAP] = xml()
        self.assertEqual(self.scan(2)["posts"][0]["status"], "pending")
        late = self.scan(15)
        self.assertEqual(late["outcome"], "findings")
        self.assertEqual(late["posts"][0]["status"], "missing")
        self.maps[MAP] = xml(STORY)
        row = self.scan(20)["posts"][0]
        self.assertEqual(row["delay_seconds"], {"after": 900, "by": 1200})
        self.maps[MAP] = xml()
        lost = self.scan(22)["posts"][0]
        self.assertEqual(lost["status"], "disappeared")
        self.assertEqual(lost["last_absent_at"], "2026-01-02T12:22:00Z")
        self.assertEqual(lost["delay_seconds"], row["delay_seconds"])
        self.maps[MAP] = xml(STORY)
        restored = self.scan(24)["posts"][0]
        self.assertEqual(restored["status"], "present")
        self.assertEqual(restored["first_seen_at"], row["first_seen_at"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM runs").fetchone()[0], 5)

    def test_policy_is_opt_in_and_exclusions_break_continuity(self):
        self.scan(1)
        self.maps[MAP] = xml()
        self.assertEqual(self.scan(20, expect_all=False)["posts"][0]["status"], "unassessed")
        self.assertEqual(self.scan(21, expect_all=False, expect_ids=(1,))["posts"][0]["status"], "missing")
        self.maps[MAP] = xml(STORY)
        self.scan(22)
        self.maps[MAP] = xml()
        for opts in ({"exclude_ids": (1,)}, {"exclude_urls": (STORY,)}):
            self.assertEqual(self.scan(23, **opts)["posts"][0]["status"], "excluded")
        for key, value in (("content", {"protected": True}),
                           ("yoast_head_json", {"robots": {"index": "noindex"}}),
                           ("yoast_head_json", {"canonical": SITE + "/another/"})):
            self.pages[0][0][key] = value
            self.assertEqual(self.scan(24)["posts"][0]["status"], "excluded")
            self.pages = [[post()]]
        self.assertEqual(self.scan(25)["posts"][0]["status"], "missing")

    def test_rest_pages_use_gmt_window_and_skip_out_of_window_posts(self):
        older = post(2, SITE + "/older/")
        older["date_gmt"] = "2026-01-02T11:00:00"
        self.pages = [[post()], [older]]
        report = self.scan(10, window_hours=1, per_page=1)
        self.assertEqual([r["id"] for r in report["posts"]], [1])
        self.assertEqual(report["coverage"]["rest_pages_read"], 2)
        self.assertEqual(report["coverage"]["rest_total"], 2)
        self.assertEqual(parse_qs(urlsplit(self.requests[1]).query)["page"], ["2"])
        self.assertIn("after", parse_qs(urlsplit(self.requests[0]).query))

    def test_recursive_maps_count_only_direct_locations_and_trace_duplicates(self):
        a, b, c = (SITE + path for path in ("/a.xml", "/b.xml", "/c.xml.gz"))
        import gzip
        image = (b'<image:image xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">'
                 b'<image:loc>https://example.test/image</image:loc></image:image>')
        self.maps = {MAP: xml(a, b, index=True), a: xml(c, index=True),
                     b: xml(STORY, STORY).replace(b"</url>", image + b"</url>"),
                     c: gzip.compress(xml("https://EXAMPLE.test/story#top"))}
        report = self.scan()
        self.assertEqual(report["outcome"], "findings")
        self.assertEqual(report["coverage"]["maps_read"], 4)
        self.assertEqual(report["coverage"]["url_entries"], 3)
        self.assertEqual(report["duplicates"], [{"url": SITE + "/story", "count": 3,
                                                  "sources": {b: 2, c: 1}}])
        self.assertEqual(report["posts"][0]["status"], "present")

    def test_nested_core_elements_in_map_entries_invalidate_the_document(self):
        child = SITE + "/child.xml"
        self.maps[child] = xml(STORY)
        for index in (False, True):
            for nested in (b"<sitemap/>", b"<url/>", b"<extra><loc>hidden</loc></extra>",
                           b'<extra xmlns=""><url/></extra>'):
                with self.subTest(index=index, nested=nested):
                    data = xml(child if index else STORY, index=index)
                    self.maps[MAP] = data.replace(b"</loc>", b"</loc>" + nested)
                    report = self.scan(20)
                    self.assertEqual(report["outcome"], "incomplete")
                    self.assertEqual(report["posts"][0]["status"], "unknown")

    def test_map_entries_reject_stray_text_before_or_after_fields(self):
        child = SITE + "/child.xml"
        self.maps[child] = xml(STORY)
        for index in (False, True):
            for before, after in ((b"oops", b""), (b"", b"oops"), (b"", b"<lastmod/>oops")):
                with self.subTest(index=index, before=before, after=after):
                    data = xml(child if index else STORY, index=index)
                    data = data.replace(b"<loc>", before + b"<loc>")
                    self.maps[MAP] = data.replace(b"</loc>", b"</loc>" + after)
                    self.assertEqual(self.scan(20)["outcome"], "incomplete")

    def test_failed_child_is_not_an_absence_or_a_success(self):
        self.scan(5)
        bad, good = SITE + "/bad.xml", SITE + "/good.xml"
        self.maps = {MAP: xml(bad, good, index=True), bad: b"<broken", good: xml()}
        result = self.scan(25)
        self.assertEqual(result["outcome"], "incomplete")
        self.assertEqual(result["coverage"]["maps_read"], 2)
        self.assertFalse(result["coverage"]["complete"])
        self.assertEqual(result["errors"][0]["source"], bad)
        row, = result["posts"]
        self.assertEqual(row["status"], "unknown")
        self.assertIsNone(row["observed"])
        self.assertIsNone(row["last_absent_at"])
        self.maps = {MAP: xml()}
        self.assertEqual(self.scan(30)["posts"][0]["status"], "disappeared")

    def test_complete_rest_without_post_ends_series_even_if_xml_failed(self):
        self.scan(3)
        self.pages = [[]]
        self.maps[MAP] = b"broken"
        failed = self.scan(10)
        self.assertEqual(failed["outcome"], "incomplete")
        self.pages = [[post()]]
        self.maps[MAP] = xml()
        row, = self.scan(20)["posts"]
        self.assertEqual(row["status"], "missing")
        self.assertEqual(row["comparison"], "no_baseline")
        self.assertIsNone(row["first_seen_at"])
        self.assertTrue(failed["coverage"]["rest_complete"])

    def test_partial_rest_does_not_overwrite_prior_complete_evidence(self):
        self.pages.append([post(2, SITE + "/other")])
        self.maps = {MAP: xml(STORY, SITE + "/other")}
        self.scan(3, per_page=1)
        normal = self.fetch

        def flaky(url):
            if parse_qs(urlsplit(url).query).get("page") == ["2"]:
                raise TimeoutError()
            return normal(url)

        self.fetch = flaky
        self.maps = {MAP: xml()}
        report = self.scan(20, per_page=1)
        self.assertEqual(report["outcome"], "incomplete")
        self.assertEqual(report["coverage"]["rest_pages_read"], 1)
        self.assertEqual(report["posts"][0]["status"], "unknown")
        self.fetch = normal
        rows = self.scan(21, per_page=1)["posts"]
        self.assertEqual([p["status"] for p in rows], ["disappeared"] * 2)

    def test_turning_off_expectations_during_rest_failure_ends_presence_series(self):
        self.scan(3)
        self.pages = [[{}]]
        failed = self.scan(8, expect_all=False)
        self.assertFalse(failed["coverage"]["rest_complete"])
        self.assertEqual(failed["posts"], [])
        self.pages = [[post()]]
        self.maps[MAP] = xml()
        row, = self.scan(20)["posts"]
        self.assertEqual(row["status"], "missing")
        self.assertIsNone(row["first_seen_at"])

    def test_each_intervening_allowlist_breaks_only_changed_unseen_series(self):
        other, kept = SITE + "/other/", SITE + "/kept/"
        items = [post(), post(2, other), post(3, kept)]
        self.pages = [items]
        self.maps[MAP] = xml(STORY, other, kept)
        initial = self.scan(3, expect_all=False, expect_ids=(1, 3))
        self.pages = [[{}]]
        self.scan(8, expect_all=False, expect_ids=(3,))
        self.scan(9, expect_all=True)
        self.scan(10, expect_all=False, expect_ids=(1, 3))
        self.pages = [items]
        self.maps[MAP] = xml()
        rows = self.scan(20, expect_all=False, expect_ids=(1, 3))["posts"]
        self.assertEqual([p["status"] for p in rows], ["missing", "unassessed", "disappeared"])
        self.assertEqual([p["first_seen_at"] for p in rows],
                         [None, None, initial["posts"][2]["first_seen_at"]])

    def test_manual_exclusions_during_rest_failure_break_only_matching_series(self):
        other, kept = SITE + "/other/", SITE + "/kept/"
        self.pages = [[post(), post(2, other), post(3, kept)]]
        self.maps[MAP] = xml(STORY, other, kept)
        self.scan(3)
        normal = self.fetch

        def unavailable(url):
            if url != MAP:
                raise TimeoutError()
            return normal(url)

        self.fetch = unavailable
        failed = self.scan(8, exclude_ids=(1,), exclude_urls=(other.rstrip("/"),))
        self.assertFalse(failed["coverage"]["rest_complete"])
        self.assertEqual(failed["posts"], [])
        self.scan(10)
        self.fetch = normal
        self.maps[MAP] = xml()
        rows = self.scan(20)["posts"]
        self.assertEqual([p["status"] for p in rows], ["missing", "missing", "disappeared"])
        for row in rows[:2]:
            self.assertNotEqual(row["comparison"], "same_series")
            self.assertIsNone(row["first_seen_at"])

    def test_untrustworthy_rest_never_counts_as_complete(self):
        normal = self.fetch
        for sample in (None, b"not JSON", [post(), post()], [{"id": 1}],
                       [dict(post(), status="draft")], [dict(post(), date_gmt=None)],
                       [dict(post(), link="/relative")], [dict(post(), content="hidden")], []):
            with self.subTest(sample=sample):
                def invalid(url):
                    if url == MAP:
                        return normal(url)
                    total = len(sample) if isinstance(sample, list) and sample else 1
                    headers = {} if sample is None else {"x-wp-totalpages": "1", "x-wp-total": str(total)}
                    return headers, sample if isinstance(sample, bytes) else json.dumps(sample).encode()
                self.fetch = invalid
                self.assertEqual(self.scan(30)["outcome"], "incomplete")

    def test_protected_flag_must_be_boolean_when_supplied(self):
        for value in ("false", 0, 1, None, [], {}):
            with self.subTest(value=value):
                self.pages = [[dict(post(), content={"protected": value})]]
                report = self.scan(30)
                self.assertEqual(report["outcome"], "incomplete")
                self.assertEqual(report["posts"], [])
        self.pages = [[dict(post(), content={})]]
        self.assertEqual(self.scan(30)["outcome"], "ok")

    def test_invalid_yoast_metadata_never_implies_eligibility(self):
        for seo in ([], False, None, {"robots": []}, {"robots": False}, {"robots": None},
                    {"robots": {"index": "unknown"}}, {"robots": {"index": ["noindex"]}},
                    {"robots": {"index": False}}, {"robots": {"index": None}},
                    {"robots": {"index": ""}}, {"canonical": ""}, {"canonical": False},
                    {"canonical": None}, {"canonical": []}, {"canonical": "/relative"}):
            with self.subTest(seo=seo):
                self.pages = [[post(yoast_head_json=seo)]]
                report = self.scan(30)
                self.assertEqual(report["outcome"], "incomplete")
                self.assertEqual(report["posts"], [])
        self.pages = [[post(yoast_head_json={"robots": {"index": "index"}, "canonical": STORY})]]
        self.assertEqual(self.scan(30)["outcome"], "ok")

    def test_unpaired_surrogates_in_rest_urls_make_the_page_incomplete(self):
        for item in (post(link=STORY + "\ud800"), post(link=STORY + "?q=\udfff"),
                     post(yoast_head_json={"canonical": STORY + "\ud800"})):
            with self.subTest(item=item):
                self.pages = [[item]]
                report = self.scan(30)
                self.assertEqual(report["outcome"], "incomplete")
                self.assertEqual(report["errors"][0]["code"], "invalid_rest_page")
                self.assertEqual(report["posts"], [])

    def test_fail_closed_for_ambiguous_or_unreadable_maps(self):
        for data in (b"<html/>", b"<urlset><url/></urlset>", b"<sitemapindex/>",
                     b"<urlset><url><loc>/relative</loc></url></urlset>",
                     b"<urlset><sitemap/></urlset>", b"<!DOCTYPE urlset><urlset/>",
                     b"<urlset xmlns='urn:not-sitemap'/>", b"\x1f\x8bcorrupt",
                     b'<urlset xmlns:n="http://www.google.com/schemas/sitemap-news/0.9">'
                     b'<url><loc>https://example.test/story/</loc><n:news/></url></urlset>'):
            with self.subTest(data=data):
                self.maps = {MAP: data}
                self.assertEqual(self.scan(25)["outcome"], "incomplete")

    def test_same_origin_traversal_reads_ordinary_maps_even_with_news_filenames(self):
        other = "https://unrelated.test/map.xml"
        news = SITE + "/news-sitemap.xml"
        good = SITE + "/posts.xml"
        self.maps = {MAP: xml(other, good, news, index=True), good: xml(), news: xml(STORY)}
        result = self.scan(25)
        self.assertNotIn(other, self.requests)
        self.assertIn(news, self.requests)
        self.assertIn(good, self.requests)
        self.assertEqual(result["outcome"], "incomplete")
        self.maps[MAP] = xml(good, news, index=True)
        report = self.scan(28)
        self.assertEqual(report["coverage"]["news_skipped"], [])
        self.assertEqual(report["outcome"], "ok")
        self.assertEqual(report["posts"][0]["sources"], {news: 1})
        self.maps[MAP] = xml(MAP, index=True)
        self.assertEqual(self.scan(29)["outcome"], "incomplete")

    def test_only_confirmed_news_only_children_are_skipped(self):
        ordinary, news = SITE + "/posts.xml", SITE + "/recent.xml"
        marker = b'<n:news xmlns:n="http://www.google.com/schemas/sitemap-news/0.9"/>'
        self.maps = {MAP: xml(ordinary, news, index=True), ordinary: xml(),
                     news: xml(STORY).replace(b"</url>", marker + b"</url>")}
        report = self.scan(25)
        self.assertEqual(report["coverage"]["news_skipped"], [news])
        self.assertTrue(report["coverage"]["complete"])
        self.assertEqual(report["posts"][0]["status"], "missing")
        self.assertEqual(report["coverage"]["url_entries"], 0)
        self.maps[MAP] = xml(news, index=True)
        self.assertEqual(self.scan(26)["outcome"], "incomplete")
        self.maps[MAP] = xml(ordinary, news, index=True)
        self.maps[news] = xml(STORY, SITE + "/other").replace(b"</url>", marker + b"</url>", 1)
        mixed = self.scan(27)
        self.assertEqual(mixed["outcome"], "incomplete")
        self.assertEqual(mixed["coverage"]["news_skipped"], [])
        self.assertEqual(mixed["posts"][0]["status"], "unknown")

    def test_document_aliases_fail_without_counting_duplicate_pages(self):
        child = SITE + "/posts.xml"
        for alias in ("https://EXAMPLE.test/posts.xml", child + "#"):
            with self.subTest(alias=alias):
                self.maps = {MAP: xml(child, alias, index=True), child: xml(STORY), alias: xml(STORY)}
                report = self.scan(20)
                self.assertEqual(report["outcome"], "incomplete")
                self.assertEqual(report["errors"][0]["code"], "repeated_or_invalid_child")
                self.assertNotIn(alias, self.requests)
                self.assertEqual(report["coverage"]["url_entries"], 1)
                self.assertEqual(report["duplicates"], [])
        distinct = child + "?page=2"
        self.maps = {MAP: xml(child, distinct, index=True), child: xml(), distinct: xml(STORY)}
        self.assertEqual(self.scan(21)["outcome"], "ok")

    def test_empty_path_and_slash_are_the_same_child_document(self):
        self.maps = {MAP: xml(SITE, SITE + "/", index=True), SITE: xml(STORY), SITE + "/": xml(STORY)}
        report = self.scan(20)
        self.assertEqual(report["outcome"], "incomplete")
        self.assertEqual(report["errors"][0]["code"], "repeated_or_invalid_child")
        self.assertNotIn(SITE + "/", self.requests)
        self.assertEqual(report["coverage"]["url_entries"], 1)
        self.assertEqual(report["duplicates"], [])

    def test_empty_path_root_cannot_be_revisited_with_a_slash(self):
        from wp_sitemap_watch import Config, check
        self.maps = {SITE: xml(SITE + "/", index=True), SITE + "/": xml(STORY)}
        report = check(Config(SITE, SITE, expect_all=True), self.db, fetch=self.fetch, clock=lambda: START)
        self.assertEqual(report["outcome"], "incomplete")
        self.assertEqual(report["errors"][0]["code"], "repeated_or_invalid_child")
        self.assertNotIn(SITE + "/", self.requests)
        self.assertEqual(report["duplicates"], [])

    def test_precise_observation_clock_and_overlapping_history(self):
        from wp_sitemap_watch import Config, check
        from itertools import count
        times = count(60, 10)
        clock = lambda: START + timedelta(seconds=next(times))
        config = Config(SITE, MAP, expect_all=True)
        child = SITE + "/later.xml"
        first = SITE + "/first.xml"
        self.maps = {MAP: xml(first, child, index=True), first: xml(STORY), child: xml()}
        result = check(config, self.db, fetch=self.fetch, clock=clock)
        self.assertLess(result["posts"][0]["first_seen_at"], result["checked_at"])
        self.assertEqual(result["started_at"], "2026-01-02T12:01:00Z")
        with self.assertRaises(ValueError):
            self.scan(0)

    def test_config_rejects_unsafe_or_impossible_settings_without_io(self):
        from wp_sitemap_watch import Config
        for options in ({"per_page": 101}, {"window_hours": 0}, {"grace_minutes": -1},
                        {"timeout": 0}, {"expect_ids": (-1,)}, {"exclude_urls": ("bad",)}):
            with self.assertRaises(ValueError):
                Config(SITE, MAP, **options)
        for site in ("file:///tmp", "https://user@example.test", SITE + "?q=123"):
            with self.assertRaises(ValueError):
                Config(site, MAP)

    def test_observation_only_is_not_a_clean_bill_of_health(self):
        self.maps[MAP] = xml()
        observed = self.scan(30, expect_all=False)
        self.assertEqual(observed["outcome"], "observed")
        self.assertEqual(observed["summary"], {"unassessed": 1})
        self.assertEqual(observed["coverage"]["maps"][0]["url"], MAP)
        self.assertEqual(observed["coverage"]["maps"][0]["entries"], 0)
        self.pages = [[]]
        self.assertEqual(self.scan(31)["outcome"], "observed")

    def test_unicode_permalinks_equal_encoded_paths_but_keep_query_and_scheme(self):
        self.pages = [[post(link=SITE + "/東京/"), post(2, SITE + "/?p=2"),
                       post(3, "http://example.test/story/")]]
        self.maps[MAP] = xml(SITE + "/%e6%9d%b1%e4%ba%ac/", SITE + "/?p=3", STORY)
        rows = self.scan(30)["posts"]
        self.assertEqual([p["status"] for p in rows], ["present", "missing", "missing"])

    def test_scan_spanning_the_grace_deadline_is_not_prematurely_missing(self):
        from wp_sitemap_watch import Config, check
        from itertools import count
        self.maps[MAP] = xml()
        times = count(14 * 60, 90)
        report = check(Config(SITE, MAP, expect_all=True), self.db, fetch=self.fetch,
                       clock=lambda: START + timedelta(seconds=next(times)))
        self.assertEqual(report["posts"][0]["status"], "pending")
        self.maps[MAP] = xml(STORY)
        self.assertEqual(self.scan(20)["posts"][0]["delay_seconds"]["after"], 840)

    def test_malformed_text_and_empty_child_reference_are_not_empty_inventories(self):
        for xml_body in (b"<urlset>temporarily unavailable</urlset>",
                         b"<urlset><url><loc>https://example.test</loc></url>ERROR</urlset>",
                         b"<sitemapindex><sitemap><loc/></sitemap></sitemapindex>"):
            self.maps[MAP] = xml_body
            self.assertEqual(self.scan(20)["outcome"], "incomplete")

    def test_partial_sighting_never_establishes_a_disappearance_baseline(self):
        self.maps = {MAP: xml(SITE + "/yes.xml", SITE + "/bad.xml", index=True),
                     SITE + "/yes.xml": xml(STORY), SITE + "/bad.xml": b"broken"}
        initial = self.scan(5)["posts"][0]
        self.assertEqual(initial["status"], "present")
        self.assertIsNone(initial["last_complete_status"])
        self.maps = {MAP: xml()}
        row = self.scan(20)["posts"][0]
        self.assertEqual(row["status"], "missing")
        self.assertEqual(row["first_seen_at"], initial["first_seen_at"])
        self.assertEqual(row["first_seen_coverage"], "incomplete")

    def test_changed_post_identity_is_a_new_series(self):
        self.scan(1)
        self.maps[MAP] = xml()
        self.pages = [[post(link=SITE + "/corrected")]]
        row = self.scan(22)["posts"][0]
        self.assertEqual(row["status"], "missing")
        self.assertIsNone(row["first_seen_at"])
        self.assertEqual(row["comparison"], "identity_changed")
        self.pages = [[]]
        self.scan(23)
        self.pages = [[post()]]
        self.assertEqual(self.scan(24)["posts"][0]["comparison"], "no_baseline")
