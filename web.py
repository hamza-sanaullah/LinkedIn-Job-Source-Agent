"""Bounded public HTTPS inspection for evidence and redirects."""
import http.client
import ipaddress
import re
import socket
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from .http_client import NoRedirect
from .urls import blocked_host, board_from_observed


class PageError(Exception):
    pass


def public_addresses(host: str) -> list[str]:
    try:
        addresses = list(dict.fromkeys(info[4][0] for info in
                         socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)))
        if not addresses or any(not ipaddress.ip_address(a).is_global for a in addresses):
            raise PageError("Destination is not a public address")
        return addresses
    except (OSError, ValueError):
        raise PageError("Destination could not be resolved") from None


class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, address):
        super().__init__(host, timeout=10, context=ssl.create_default_context())
        self.address = address

    def connect(self):
        sock = socket.create_connection((self.address, 443), self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except Exception:
            sock.close()
            raise


class PageParser(HTMLParser):
    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.links = []
        self.words = []
        self.title = []
        self.in_title = False
        self.hidden = 0
        self.anchor = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("script", "style", "noscript"):
            self.hidden += 1
        if tag == "title":
            self.in_title = True
        if tag == "a" and attrs.get("href") and not self.hidden:
            self.anchor = [urljoin(self.base, attrs["href"]), []]
        if tag == "iframe" and attrs.get("src"):
            target = urljoin(self.base, attrs["src"])
            if board_from_observed(target):
                self.links.append((target, "Embedded jobs board"))

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self.hidden:
            self.hidden -= 1
        if tag == "title":
            self.in_title = False
        if tag == "a" and self.anchor:
            self.links.append((self.anchor[0], " ".join(self.anchor[1]).strip()))
            self.anchor = None

    def handle_data(self, data):
        if self.hidden:
            return
        value = data.strip()
        if not value:
            return
        self.words.append(value)
        if self.in_title:
            self.title.append(value)
        if self.anchor:
            self.anchor[1].append(value)


@dataclass
class Page:
    url: str
    redirects: list[str]
    title: str
    text: str
    links: list[tuple[str, str]]
    method: str = "http"


def request_page(url, parts, address):
    """Respect the configured system proxy. Redirects are checked by the caller."""
    headers = {
        "User-Agent": "JobNova-Source-Agent/0.2",
        "Accept": "text/html",
        "Accept-Encoding": "identity",
    }
    if urllib.request.getproxies().get("https"):
        request = urllib.request.Request(url, headers=headers)
        try:
            response = urllib.request.build_opener(NoRedirect()).open(request, timeout=10)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            return response.status, response.headers, response.read(2_000_001) if response.status == 200 else b""

    connection = PinnedHTTPS(parts.hostname, address)
    try:
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        return response.status, response.headers, response.read(2_000_001) if response.status == 200 else b""
    finally:
        connection.close()


def fetch_page(url: str) -> Page:
    history = []
    for _ in range(7):
        try:
            parts = urlsplit(url)
            if blocked_host(parts.hostname):
                raise PageError("Destination is outside the approved network scope")
            if (parts.scheme != "https" or not parts.hostname or parts.username or
                    parts.password or parts.port not in (None, 443)):
                raise PageError("Only public HTTPS pages are supported")
            if url in history:
                raise PageError("Redirect loop")
            history.append(url)
            addresses = public_addresses(parts.hostname)
            status, headers, raw = request_page(url, parts, addresses[0])
            if status in (301, 302, 303, 307, 308):
                location = headers.get("Location")
                if not location:
                    raise PageError("Redirect without a destination")
                url = urljoin(url, location)
                continue
            if status in (429, 502, 503, 504):
                raise PageError(f"Page returned HTTP {status} (temporary)")
            if status != 200:
                raise PageError(f"Page returned HTTP {status}")
            if "html" not in (headers.get("Content-Type") or "").lower():
                raise PageError("Destination is not an HTML page")
            if len(raw) > 2_000_000:
                raise PageError("Page exceeds inspection limit")
            charset = headers.get_content_charset() or "utf-8"
            parser = PageParser(url)
            html = raw.decode(charset, errors="replace")
            parser.feed(html)
            # Some careers pages embed the board URL in script configuration.
            for target in re.findall(r"https?://[^\s\"'<>\\]+", html.replace("\\/", "/")):
                target = target.rstrip("),;}")
                if board_from_observed(target) and not any(u == target for u, _ in parser.links):
                    parser.links.append((target, "Embedded jobs board"))
            return Page(url, history, " ".join(parser.title),
                        " ".join(parser.words), parser.links)
        except PageError:
            raise
        except (OSError, ValueError, LookupError, http.client.HTTPException):
            raise PageError("Page could not be fetched") from None
    raise PageError("Too many redirects")
