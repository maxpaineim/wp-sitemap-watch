# Security and privacy

Run WP Sitemap Watch only against URLs you trust. The CLI can reach any address your machine can reach, including local services. Don't expose it as a service that accepts arbitrary URLs.

The CLI refuses redirects and restricts child sitemaps to the root sitemap's origin. Neither check restricts the initial site and sitemap URLs to public addresses. If you're unsure about an input, restrict network access before running the check.

Use public HTTPS URLs without credentials or signed query strings. Python's HTTP client may use your system proxy settings. Keep Python and its XML and TLS libraries up to date. The size and request limits reduce the risk of resource exhaustion but can't prevent every denial of service.

## Storing reports

The SQLite database is unencrypted. Reports include the configured URLs, post metadata, exclusions and sitemap locations. Store the database and saved output in a private directory outside the web root. WP Sitemap Watch has no telemetry or account integration.

## Reporting a vulnerability

Keep credentials, real reports and sensitive reproduction steps out of public issues. Contact the maintainer through a verified private channel before sharing details. The project does not host a disclosure form.
