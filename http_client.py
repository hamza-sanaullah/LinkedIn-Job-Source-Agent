"""Authenticated JSON HTTP client restricted to approved provider hosts."""

import json
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from .models import ProviderError


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


RETRYABLE_STATUS_CODES = {429, 502, 503, 504}


def request_json(url: str, token: str, body: dict | None, provider: str, timeout: int = 120):
    if not token:
        raise ProviderError(f"{provider} credential is missing")
    destination = urlsplit(url)
    host = (destination.hostname or "").lower()
    approved = (
        (provider == "Apify" and host == "api.apify.com")
        or (provider == "Kimi" and host.endswith(".maas.aliyuncs.com"))
    )
    if (destination.scheme != "https" or not approved or destination.username
            or destination.password or destination.port not in (None, 443)):
        raise ProviderError(f"{provider} endpoint is outside the approved scope")

    last_error = None
    for attempt in range(2):
        request = urllib.request.Request(
            url,
            data=json.dumps(body).encode() if body is not None else None,
            method="POST" if body is not None else "GET",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            last_error = ProviderError(f"{provider} returned HTTP {exc.code}")
            if exc.code in RETRYABLE_STATUS_CODES and attempt == 0:
                time.sleep(1)
                continue
            raise last_error from None
        except (OSError, ValueError, urllib.error.URLError):
            last_error = ProviderError(f"{provider} request failed or returned invalid JSON")
            if attempt == 0:
                time.sleep(1)
                continue
            raise last_error from None
    raise last_error
