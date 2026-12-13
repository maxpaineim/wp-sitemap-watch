# Security and privacy

This is a local CLI for trusted operators. Do not expose it as a service accepting arbitrary URLs. It can reach addresses available to the calling machine, including local addresses. Same-origin checks on child maps and refusal of redirects are not a network sandbox. Use a restricted network environment when input trust is uncertain.

Use public HTTPS endpoints without credentials or signed query strings. Requests use the Python standard library and may honor system proxy settings. Reports contain the configured URLs, post metadata, exclusions and sitemap locations. Store them in a private directory outside the web root. The SQLite database is not encrypted. No analytics or account integration is included.

Use a maintained Python with current XML and TLS libraries. Resource limits reduce but do not eliminate denial-of-service risks. Do not post real reports, credentials or sensitive reproduction details in public issues. For a private report, contact the maintainer through a verified private channel before sharing details. This local edition has no hosted disclosure endpoint.
