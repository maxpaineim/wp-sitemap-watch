"""URL validation shared by the REST and sitemap readers."""
from http.client import HTTPException
from urllib.parse import urlsplit
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener


def absolute(url):
    if not isinstance(url, str) or any(c.isspace() or ord(c) < 32 for c in url) or "\\" in url:
        raise ValueError("Invalid URL")
    url.encode("utf-8")  # Reject lone JSON surrogates before URL comparison.
    parts = urlsplit(url)
    if (parts.scheme not in ("http", "https") or not parts.hostname
            or parts.username is not None or parts.port == 0):
        raise ValueError("Use absolute HTTP(S) URLs without credentials")
    return parts


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def error_code(exc, fallback):
    if isinstance(exc, HTTPError):
        exc.close()
        return f"http_{exc.code}"
    if isinstance(exc, OSError):
        return "network"
    return fallback


def client(timeout):
    opener = build_opener(NoRedirect())

    def fetch(url):
        request = Request(url, headers={"User-Agent": "WP-Sitemap-Watch/0.1",
                                        "Accept-Encoding": "identity"})
        try:
            with opener.open(request, timeout=timeout) as response:
                if response.status != 200:
                    raise OSError("Unexpected HTTP status")
                data = response.read(52_428_801)
                if len(data) > 52_428_800:
                    raise OSError("Response too large")
                size = response.headers.get("Content-Length")
                if size is not None and int(size) != len(data):
                    raise OSError("Truncated response")
                return {k.lower(): v for k, v in response.headers.items()}, data
        except HTTPException as exc:
            raise OSError("HTTP protocol error") from exc

    return fetch