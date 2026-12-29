"""URL and identity helpers shared by discovery and verification."""

import re
from urllib.parse import parse_qs, urlsplit, urlunsplit

ATS_HOSTS = {
    "jobs.ashbyhq.com", "jobs.lever.co", "boards.greenhouse.io", "job-boards.greenhouse.io",
    "jobs.smartrecruiters.com", "apply.workable.com", "jobs.jobvite.com",
}
CAREERS = re.compile(
    r"careers?|open roles|open positions|job openings|job opportunities|\bjobs\b", re.I
)


def hostname(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def blocked_host(host: str) -> bool:
    """Do not contact unapproved Braintrust endpoints during discovery."""
    return "braintrust" in (host or "").lower()


EDITORIAL_PATH_SEGMENTS = ("/blog/", "/news/", "/articles/", "/press/", "/events/", "/stories/")


def is_editorial_page(url: str) -> bool:
    """Filter out blog/news/article pages so they are never treated as job postings."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        path = (parts.path or "").lower()
        if any(tag in host for tag in ("blog.", "news.", "press.")):
            return True
        return any(seg in path for seg in EDITORIAL_PATH_SEGMENTS)
    except ValueError:
        return False


def is_ats(url: str) -> bool:
    host = hostname(url)
    return host in ATS_HOSTS or host.endswith(".myworkdayjobs.com")


def https_url(url: str | None) -> str:
    if not isinstance(url, str):
        return ""
    try:
        value = url.strip()
        # Some crawler responses provide a bare website domain.
        if re.fullmatch(r"(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}(?:/[^\s]*)?", value):
            value = "https://" + value
        parts = urlsplit(value)
        if (parts.scheme not in ("http", "https") or not parts.hostname or
                blocked_host(parts.hostname) or parts.username
                or parts.password or parts.port not in (None, 80, 443)):
            return ""
        return urlunsplit(("https", parts.hostname, parts.path or "/", parts.query, ""))
    except ValueError:
        return ""


LEGAL_SUFFIXES = {
    "llc", "inc", "incorporated", "ltd", "limited", "corp", "corporation",
    "gmbh", "plc", "lp", "llp", "ag", "bv", "nv", "pty", "srl", "sarl",
}


def normalized(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (text or "").lower()))


def brand_variants(name: str) -> list[str]:
    words = normalized(name).split()
    if not words:
        return []
    variants = [" ".join(words)]
    stripped = [w for w in words if w not in LEGAL_SUFFIXES]
    if stripped and stripped != words:
        variants.append(" ".join(stripped))
    if len(stripped) >= 2 and len(stripped[0]) >= 5:
        variants.append(stripped[0])
    return list(dict.fromkeys(variants))


def contains_name(text: str, name: str) -> bool:
    haystack = f" {normalized(text)} "
    if not haystack.strip():
        return False
    return any(f" {variant} " in haystack for variant in brand_variants(name))


def linkedin_id(url: str) -> str:
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if parts.scheme != "https" or parts.username or parts.password or parts.port not in (None, 443):
            raise ValueError
        if host != "linkedin.com" and not host.endswith(".linkedin.com"):
            raise ValueError
        match = re.fullmatch(r"/jobs/view/(?:[^/]*-)?(\d+)/?", parts.path)
        if match:
            return match.group(1)
        if parts.path.rstrip("/") == "/jobs/search":
            value = parse_qs(parts.query).get("currentJobId", [""])[0]
            if value.isdigit():
                return value
    except (ValueError, TypeError):
        pass
    raise ValueError("Expected an HTTPS LinkedIn job URL with a numeric job ID")


def canonical_linkedin_url(url: str) -> str:
    try:
        return f"https://www.linkedin.com/jobs/view/{linkedin_id(url)}/"
    except ValueError:
        return url


def board_dedupe_key(url: str) -> str:
    """Collapse Workday locale prefixes (/en-US/Search == /Search) and query strings."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().removeprefix("www.")
        path = parts.path.rstrip("/")
        if host.endswith(".myworkdayjobs.com"):
            segments = [s for s in path.split("/") if s]
            if segments and re.fullmatch(r"[a-z]{2}-[A-Z]{2}", segments[0]):
                segments = segments[1:]
            path = "/" + "/".join(segments)
        return f"https://{host}{path.lower()}"
    except ValueError:
        return url


def board_from_observed(url: str) -> str:
    """Trim an observed ATS URL to its board. Never generate a company slug."""
    url = https_url(url)
    if not url or not is_ats(url):
        return ""
    parts = urlsplit(url)
    segments = [segment for segment in parts.path.split("/") if segment]
    if hostname(url) in {"boards.greenhouse.io", "job-boards.greenhouse.io"} and (
        parts.path.rstrip("/") == "/embed/job_board"
    ):
        slug = parse_qs(parts.query).get("for", [""])[0]
        if re.fullmatch(r"[A-Za-z0-9_-]+", slug):
            return urlunsplit(("https", parts.hostname, "/" + slug, "", ""))
    if hostname(url).endswith(".myworkdayjobs.com"):
        # Preserve the observed locale and site name before the /job/ segment.
        if segments and re.fullmatch(r"[a-z]{2}-[A-Z]{2}", segments[0]):
            count = 2
        else:
            count = 1
        if (len(segments) < count or not all(re.fullmatch(r"[A-Za-z0-9_-]+", s)
                                             for s in segments[:count])
                or segments[count:count + 1] not in ([], ["job"])):
            return ""
        return urlunsplit(("https", parts.hostname, "/" + "/".join(segments[:count]), "", ""))
    if not segments or not re.fullmatch(r"[A-Za-z0-9_-]+", segments[0]):
        return ""
    if segments[0].lower() in ("embed", "jobs", "application", "api"):
        return ""
    return urlunsplit(("https", parts.hostname, "/" + segments[0], "", ""))


def same_site(url: str, base: str) -> bool:
    host, base_host = hostname(url), hostname(base)
    return bool(host and base_host) and (host == base_host or host.endswith("." + base_host))


def company_domain_matches(url: str, company: str) -> bool:
    """Check the brand of a domain already supplied by a source."""
    host = hostname(url)
    domain = normalized(host.rsplit(".", 1)[0]).replace(" ", "")
    if not domain:
        return False
    for variant in brand_variants(company):
        compact = variant.replace(" ", "")
        if len(compact) >= 3 and compact == domain:
            return True
        if len(compact) >= 5 and compact in domain:
            return True
    return False


def board_brand_matches(url: str, company: str) -> bool:
    """Filter unlinked search leads using their observed board identifier."""
    board = board_from_observed(url)
    if not board:
        return False
    parts = urlsplit(board)
    slug = parts.path.strip("/").split("/")[-1]
    brand = normalized(company).replace(" ", "")
    candidates = [normalized(slug).replace(" ", "")]
    if hostname(url).endswith(".myworkdayjobs.com"):
        candidates.append(hostname(url).split(".")[0].lower())
    if len(brand) < 3:
        return False
    if any(value == brand for value in candidates if len(value) >= 3):
        return True
    return len(brand) >= 4 and any(
        len(value) >= 4 and (value in brand or brand in value)
        for value in candidates
    )


def careers_index(url: str, label: str = "") -> bool:
    try:
        end = urlsplit(url).path.rstrip("/").split("/")[-1].lower()
        return end in {
            "career", "careers", "jobs", "open-roles", "open-positions",
            "job-openings", "join-us",
            "karriere", "stellen", "stellenangebote", "offene-stellen",
            "carrieres", "emplois", "empleo", "vacatures",
            "carreiras", "vagas", "lavora-con-noi",
        } or normalized(label) in {
            "careers", "jobs", "open roles", "open positions", "job openings",
            "karriere", "stellenangebote", "carrieres", "emplois",
        }
    except ValueError:
        return False


TITLE_STOPWORDS = {"the", "a", "an", "of", "and", "at", "for", "in", "on", "to", "with"}


def title_match_score(text: str, title: str) -> float:
    """Return 0.0-1.0 overlap score between job title words and target text."""
    if not text or not title:
        return 0.0
    if contains_name(text, title):
        return 1.0
    words = set(normalized(title).split()) - TITLE_STOPWORDS
    if not words:
        return 0.0
    actual = set(normalized(text).split())
    return len(words & actual) / len(words)


def title_matches(text: str, title: str) -> bool:
    return title_match_score(text, title) >= 0.8


DESCRIPTION_STOPWORDS = {
    "about", "across", "after", "along", "already", "although", "always", "among",
    "based", "being", "below", "between", "build", "building", "company", "could",
    "create", "daily", "during", "every", "experience", "first", "focus", "great",
    "growth", "having", "including", "joined", "joining", "looking", "making",
    "other", "people", "please", "position", "qualifications", "related", "remote",
    "required", "requirements", "responsibilities", "rights", "role", "roles",
    "salary", "seeking", "skills", "strong", "support", "teams", "their", "there",
    "these", "think", "those", "through", "together", "understanding", "using",
    "where", "which", "while", "within", "without", "worked", "working", "would",
    "years",
}


def description_match_score(text: str, description: str | None) -> float | None:
    """Return 0-100 keyword overlap percentage for an actual job posting page."""
    if not description or not text:
        return None
    tokens = [
        w for w in dict.fromkeys(normalized(description).split())
        if len(w) >= 5 and w not in DESCRIPTION_STOPWORDS
    ][:30]
    if len(tokens) < 6:
        return None
    page_words = set(normalized(text).split())
    hits = sum(1 for w in tokens if w in page_words)
    return round((hits / len(tokens)) * 100.0, 1)


def description_matches(text: str, description: str | None) -> bool:
    """True only when a real job posting page shares >= 40% distinctive keywords."""
    score = description_match_score(text, description)
    return score is not None and score >= 40.0
