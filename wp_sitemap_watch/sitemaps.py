"""Walk ordinary sitemap indexes and retain URL-level evidence."""
import gzip
import io
import re
import zlib
from collections import Counter, defaultdict, deque
from urllib.parse import quote, urlsplit, urlunsplit
from xml.etree import ElementTree as ET


from .transport import absolute, error_code

MAX_BYTES = 52_428_800
NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
NEWS = "{http://www.google.com/schemas/sitemap-news/0.9}news"
CORE_TAGS = {ns + tag for ns in ("", NS) for tag in ("sitemapindex", "urlset", "sitemap", "url", "loc")}


class SafeTree(ET.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise ValueError("doctype")


def reject_stray_text(element):
    if (element.text or "").strip() or any((child.tail or "").strip() for child in element):
        raise ValueError("unexpected_text")


def parse(data):
    if data.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
            data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("size_limit")
    root = ET.fromstring(data, parser=ET.XMLParser(target=SafeTree()))
    ns = NS if root.tag.startswith(NS) else ""
    index = root.tag == ns + "sitemapindex"
    if not index and root.tag != ns + "urlset":
        raise ValueError("root")
    if (index and not len(root)) or len(root) > 50_000:
        raise ValueError("map_size")
    reject_stray_text(root)
    item = ns + ("sitemap" if index else "url")
    links = []
    for child in root:
        reject_stray_text(child)
        locs = child.findall(ns + "loc")
        if child.tag != item or len(locs) != 1 or len(locs[0]):
            raise ValueError("entry")
        for field in child:
            if field is not locs[0] and any(node.tag in CORE_TAGS for node in field.iter()):
                raise ValueError("nested_entry")
        link = (locs[0].text or "").strip()
        absolute(link)
        links.append(link)
    if any("sitemap-news/" in node.tag for node in root.iter()):
        if index or not all(len(child.findall(NEWS)) == 1 for child in root):
            raise ValueError("news_extension")
        return "news", links
    return "index" if index else "urlset", links


def key(url):
    parts = urlsplit(url)
    path = quote(parts.path.rstrip("/") or "/", safe="/%:@!$&'()*+,;=-._~")
    path = re.sub(r"%[0-9a-fA-F]{2}", lambda match: match[0].upper(), path)
    return urlunsplit((parts.scheme, parts.netloc.lower(), path, parts.query, ""))


def read_maps(config, fetch, coverage, errors, clock):
    queue = deque([config.sitemap])
    sources = defaultdict(Counter)
    received = {}
    count = ordinary = entries = 0
    origin = absolute(config.sitemap)
    # Same-origin documents use the HTTP request path and query.
    scheduled = {(origin.path or "/", origin.query)}
    skipped = []
    coverage["maps"] = []
    while queue:
        source = queue.popleft()
        try:
            _, data = fetch(source)
            received[source] = clock()
            kind, links = parse(data)
        except (ET.ParseError, OSError, ValueError, EOFError, LookupError, zlib.error) as exc:
            code = "news_extension" if str(exc) == "news_extension" else "invalid_xml"
            errors.append({"source": source, "code": error_code(exc, code)})
            continue
        coverage["maps"].append({"url": source, "kind": kind,
                                 "entries": len(links), "received_at": received[source].isoformat()})
        if kind == "news":
            skipped.append(source)
        elif kind == "index":
            for child in links:
                parts = absolute(child)
                document = (parts.path or "/", parts.query)
                if len(scheduled) >= 1000:
                    errors.append({"source": source, "code": "map_limit"})
                    break
                if (parts.scheme, parts.netloc.lower()) != (origin.scheme, origin.netloc.lower()):
                    errors.append({"source": source, "code": "foreign_child"})
                elif document in scheduled or parts.fragment:
                    errors.append({"source": source, "code": "repeated_or_invalid_child"})
                else:
                    queue.append(child)
                    scheduled.add(document)
        else:
            entries += len(links)
            if entries > 1_000_000:
                errors.append({"source": source, "code": "url_limit"})
                break
            ordinary += 1
            for link in links:
                sources[key(link)][source] += 1
        count += 1
    if not ordinary and not errors:
        errors.append({"source": config.sitemap, "code": "no_ordinary_map"})
    coverage.update(maps_read=count, maps_discovered=len(scheduled), news_skipped=skipped,
                    url_entries=sum(s.total() for s in sources.values()), unique_urls=len(sources))
    return sources, received