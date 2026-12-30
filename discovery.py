"""Discover and verify jobs boards using observed links and public pages."""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from .models import ProviderError
from .urls import (
    CAREERS,
    blocked_host,
    board_brand_matches,
    board_dedupe_key,
    board_from_observed,
    careers_index,
    company_domain_matches,
    contains_name,
    description_match_score,
    hostname,
    https_url,
    is_ats,
    is_editorial_page,
    normalized,
    same_site,
    title_match_score,
    title_matches,
)
from .web import PageError


@dataclass(frozen=True)
class Candidate:
    url: str
    source: str
    parent: str | None = None
    observed_url: str | None = None

    def for_board(self):
        board = board_from_observed(self.url)
        if board and board.rstrip("/") != self.url.rstrip("/"):
            return Candidate(board, self.source, self.parent, self.observed_url or self.url)
        return self


class DiscoverySession:
    """Per-request state. Page fetches are cached only for this discovery run."""

    def __init__(self, job, search, ranker, fetch, result, on_event=None, renderer=None):
        self.job = job
        self.search = search
        self.ranker = ranker
        self.fetch = fetch
        self.renderer = renderer
        self.result = result
        self.on_event = on_event
        self.pages = {}
        self.website = ""
        self.trace = result.setdefault("attempts", [])
        self.extract_count = 0
        self.render_count = 0
        self.page_limit = 13
        self.board_page_budget = 10
        self.queue_step_limit = 24
        self.queue_steps = 0
        self.candidates_discovered = 0
        self.render_limit = 3
        self.extract_limit = 3
        self.website_verified = False
        self.website_check_detail = "Not checked yet"
        self.job_candidates = {}
        self.host_fingerprints = {}
        self.recovered_urls = set()

    def snapshot_stats(self):
        return {
            "pages_fetched": len(self.pages),
            "page_limit": self.page_limit,
            "fetched_urls": list(self.pages.keys()),
            "queue_steps": self.queue_steps,
            "queue_step_limit": self.queue_step_limit,
            "scrapingbee_renders": self.render_count,
            "render_limit": self.render_limit,
            "tavily_extractions": self.extract_count,
            "extract_limit": self.extract_limit,
            "candidates_discovered": self.candidates_discovered,
            "website_verified": self.website_verified,
            "website_check_detail": self.website_check_detail,
        }

    def emit(self, event_type, **payload):
        if self.on_event:
            self.on_event({"type": event_type, "stats": self.snapshot_stats(), **payload})

    def render_js(self, url):
        if (self.render_count >= self.render_limit or not self.renderer
                or not getattr(self.renderer, "enabled", False)):
            raise PageError("ScrapingBee renderer unavailable or budget exhausted")
        self.render_count += 1
        return self.renderer.render_page(url)

    def extract(self, url):
        if self.extract_count >= self.extract_limit or not hasattr(self.search, "extract_page"):
            raise PageError("Extraction budget exhausted or unavailable")
        self.extract_count += 1
        return self.search.extract_page(url)

    def page_summary(self, page):
        return f"method={page.method}, text={len(page.text)} chars, links={len(page.links)}"

    def record(self, stage, outcome, url=None, detail=None, urls=None, kept=None, filtered=None):
        entry = {"stage": stage, "outcome": outcome, "url": url, "detail": detail}
        if urls:
            entry["urls"] = list(urls)
        if kept:
            entry["kept"] = list(kept)
        if filtered:
            entry["filtered"] = list(filtered)
        if len(self.trace) < 120:
            self.trace.append(entry)
        self.emit("attempt", attempt=entry)

    def has_role_links(self, page):
        base = page.url.rstrip("/")
        for link, _ in page.links:
            target = https_url(link)
            if not target or target.rstrip("/") == base:
                continue
            path = urlsplit(target).path.lower()
            if any(seg in path for seg in ("/jobs/", "/job/", "/positions/", "/roles/", "/openings/", "/jobdetail/")):
                return True
        return False

    def inspect(self, url, source, allow_reserved=False):
        if url and blocked_host(hostname(url)):
            self.record("page", "scope_blocked", detail="Destination outside approved scope")
            return None
        url = https_url(url)
        if not url:
            return None
        if url not in self.pages:
            cap = self.page_limit if allow_reserved else self.board_page_budget
            if len(self.pages) >= cap:
                self.record("page", "limit_reached", url, "Page inspection budget exhausted")
                return None
            # Tier 1: Fast SSRF-pinned direct HTTP fetch
            try:
                page = self.fetch(url)
                self.pages[url] = page
                self.record("page", "retrieved", url, self.page_summary(page))
            except PageError as exc:
                self.pages[url] = None
                self.record("page", "failed", url, str(exc))
                # Tier 2: ScrapingBee JS renderer for blocked/failed pages
                if self.renderer and getattr(self.renderer, "enabled", False):
                    try:
                        rendered = self.render_js(url)
                        self.pages[url] = rendered
                        self.recovered_urls.add(url)
                        self.record("render", "retrieved", url, self.page_summary(rendered))
                    except PageError as r_exc:
                        self.record("render", "failed", url, str(r_exc))
                # Tier 3: Tavily Extract fallback for ATS pages
                if self.pages[url] is None and is_ats(url) and hasattr(self.search, "extract_page"):
                    try:
                        extracted = self.extract(url)
                        self.pages[url] = extracted
                        self.recovered_urls.add(url)
                        self.record("extract", "retrieved", url, self.page_summary(extracted))
                    except PageError:
                        self.record("extract", "failed", url)
                if self.pages[url] is None:
                    self.result["warnings"].append(f"{source}: {exc}")
            page = self.pages[url]
            # Generic SPA / static-fallback HTML detection
            if page and page.method == "http":
                host = hostname(url)
                fp = (len(page.text), len(page.links))
                same_fingerprint = host in self.host_fingerprints and self.host_fingerprints[host] == fp
                self.host_fingerprints.setdefault(host, fp)
                is_spa_candidate = (
                    allow_reserved
                    or board_from_observed(url) == url.rstrip("/")
                    or careers_index(url)
                    or (
                        bool(self.job.company_website)
                        and same_site(url, https_url(self.job.company_website))
                        and urlsplit(url).path in ("", "/")
                    )
                )
                looks_like_shell = (
                    len(page.text) < 120
                    or len(page.links) < 2
                    or (same_fingerprint and (careers_index(url) or allow_reserved))
                    or (careers_index(url) and not self.has_role_links(page))
                )
                if is_spa_candidate and looks_like_shell:
                    improved = None
                    # Tier 2: ScrapingBee JS renderer first
                    if self.renderer and getattr(self.renderer, "enabled", False):
                        try:
                            candidate_page = self.render_js(url)
                            if (len(candidate_page.text) > len(page.text)
                                    or len(candidate_page.links) > len(page.links)
                                    or self.has_role_links(candidate_page)):
                                improved = candidate_page
                            self.record("render", "retrieved", url, f"SPA shell upgraded ({self.page_summary(candidate_page)})")
                        except PageError as r_exc:
                            self.record("render", "failed", url, str(r_exc))
                    # Tier 3: Tavily Extract fallback
                    if improved is None and hasattr(self.search, "extract_page"):
                        try:
                            candidate_page = self.extract(url)
                            if (len(candidate_page.text) > len(page.text)
                                    or len(candidate_page.links) > len(page.links)
                                    or self.has_role_links(candidate_page)):
                                improved = candidate_page
                            self.record("extract", "retrieved", url, f"SPA shell fallback ({self.page_summary(candidate_page)})")
                        except PageError:
                            self.record("extract", "failed", url)
                    if improved is not None:
                        self.pages[url] = improved
                        self.recovered_urls.add(url)
                    elif len(page.text) < 120 and len(page.links) == 0:
                        self.result["warnings"].append(f"{source}: JavaScript page content was unavailable")
        return self.pages[url]

    def verify_website(self):
        if not self.job.company_website:
            self.website_verified = False
            self.website_check_detail = "Apify did not return a company website"
            self.record("company_identity", "missing", detail=self.website_check_detail)
            return None
        page = self.inspect(self.job.company_website, "company website")
        if (page and not is_ats(page.url) and
                (contains_name(page.title, self.job.company) or
                 (company_domain_matches(page.url, self.job.company)
                  and contains_name(page.text[:5000], self.job.company)))):
            self.website = page.url
            self.website_verified = True
            self.website_check_detail = "Verified: website matches employer name and domain"
            self.result["official_company_website"] = page.url
            self.result["evidence"].append({
                "source": "company website", "url": page.url, "redirects": page.redirects,
                "detail": "Crawler website identifies the employer",
            })
            self.record("company_identity", "verified", page.url, self.website_check_detail)
            return page
        self.website_verified = False
        self.website_check_detail = "Crawler website could not be tied to the employer"
        self.record("company_identity", "unverified", self.job.company_website,
                    detail=self.website_check_detail)
        return None

    def find_candidates(self, home):
        candidates = []
        apply_url = https_url(self.job.external_apply_url)
        if apply_url:
            candidates.append(Candidate(apply_url, "crawler application link"))
            self.result["job_application_url"] = apply_url
        if home:
            for link, label in home.links:
                if is_ats(link) or (same_site(link, self.website) and careers_index(link, label)):
                    candidates.append(Candidate(link, "official website link", home.url))

        site_host = hostname(self.website) if self.website else ""
        queries = []
        if not self.website:
            queries.append((f'"{self.job.company}" official website', None))
        queries += [
            (f'"{self.job.company}" "{self.job.title}" careers apply', None),
            (f'"{self.job.company}" careers jobs {site_host}'.strip(), [site_host] if site_host else None),
        ]
        for query, domains in queries:
            try:
                results = self.search.search(query, domains=domains) if domains else self.search.search(query)
                kept, filtered = [], []
                for row in results:
                    link = https_url(row["url"])
                    if link and (
                        (is_ats(link) and board_brand_matches(link, self.job.company))
                        or (not is_ats(link) and (
                            same_site(link, self.website) if self.website
                            else company_domain_matches(link, self.job.company)
                        ))
                    ):
                        candidates.append(Candidate(link, "Tavily search"))
                        kept.append(link)
                    elif row.get("url"):
                        filtered.append(row["url"])
                self.record(
                    "search", "completed",
                    detail=f"{query} ({len(kept)} kept, {len(filtered)} filtered)",
                    kept=kept, filtered=filtered,
                )
            except ProviderError as exc:
                self.result["warnings"].append(str(exc))
                self.record("search", "failed", detail=str(exc))
        if hasattr(self.search, "search_ats"):
            try:
                results = self.search.search_ats(self.job.company)
                kept, filtered = [], []
                for row in results:
                    link = https_url(row["url"])
                    if link and is_ats(link) and board_brand_matches(link, self.job.company):
                        candidates.append(Candidate(link, "Tavily ATS search"))
                        kept.append(link)
                    elif row.get("url"):
                        filtered.append(row["url"])
                self.record(
                    "ats_search", "completed",
                    detail=f"ATS search ({len(kept)} kept, {len(filtered)} filtered)",
                    kept=kept, filtered=filtered,
                )
            except ProviderError as exc:
                self.record("ats_search", "failed", detail=str(exc))
                self.result["warnings"].append(str(exc))
        return candidates

    def recover_website(self, candidates):
        """Recover the employer site via matching LinkedIn backlink or domain+title identity."""
        if self.website:
            return
        linked_path = (
            urlsplit(self.job.company_linkedin_url).path.rstrip("/")
            if self.job.company_linkedin_url else ""
        )
        for candidate in candidates[:12]:
            if is_ats(candidate.url) or hostname(candidate.url) == "linkedin.com":
                continue
            if not company_domain_matches(candidate.url, self.job.company):
                continue
            page = self.inspect(candidate.url, candidate.source)
            if not page or not company_domain_matches(page.url, self.job.company):
                continue
            root_url = "https://" + urlsplit(page.url).hostname + "/"
            home = self.inspect(root_url, "company identity")
            if not home:
                continue
            has_linkedin_backlink = bool(linked_path) and any(
                hostname(link) == "linkedin.com" and
                urlsplit(link).path.rstrip("/") == linked_path for link, _ in home.links
            )
            title_matches_company = contains_name(home.title, self.job.company)
            if has_linkedin_backlink or title_matches_company:
                self.website = home.url
                self.website_verified = True
                self.website_check_detail = (
                    "Recovered: employer page links to matching LinkedIn company"
                    if has_linkedin_backlink
                    else "Recovered: domain and page title match the employer name"
                )
                self.result["official_company_website"] = self.website
                self.result["evidence"].append({
                    "source": candidate.source, "url": home.url,
                    "detail": self.website_check_detail,
                })
                self.record("company_identity", "verified", home.url, self.website_check_detail)
                return

    def track_job_link(self, url, label):
        target = https_url(url)
        if not target or not label or is_editorial_page(target):
            return
        score = title_match_score(label, self.job.title)
        if score >= 0.45:
            prev = self.job_candidates.get(target)
            if not prev or score > prev["title_match_score"]:
                self.job_candidates[target] = {
                    "url": target,
                    "title": label[:180],
                    "title_match_score": round(score, 3),
                    "title_match_pct": round(score * 100.0, 1),
                    "description_match_pct": None,
                }

    def evaluate_job_candidates(self, board_url=None):
        """Search directly for the specific role on the verified board and inspect top candidates."""
        if board_url and not any(c["title_match_score"] >= 0.8 for c in self.job_candidates.values()):
            board_host = hostname(board_url)
            if board_host:
                query = " ".join(normalized(self.job.title).split())
                if not query:
                    return
                try:
                    results = self.search.search(query, domains=[board_host])
                    kept = []
                    for row in results:
                        u = https_url(row.get("url"))
                        if (u and u.rstrip("/") != board_url.rstrip("/")
                                and same_site(u, board_url) and not is_editorial_page(u)):
                            label = row.get("title") or self.job.title
                            self.track_job_link(u, label)
                            kept.append(u)
                    if kept:
                        self.record("job_search", "completed", detail=f'"{self.job.title}" on {board_host} ({len(kept)} hit(s))', kept=kept)
                except ProviderError:
                    pass
        if not self.job_candidates:
            return
        ranked = sorted(
            self.job_candidates.values(),
            key=lambda item: item["title_match_score"],
            reverse=True,
        )
        # Inspect up to 3 best candidate job pages using the reserved page budget.
        for item in ranked[:3]:
            page = self.pages.get(item["url"])
            if page is None and len(self.pages) < self.page_limit:
                page = self.inspect(item["url"], "job posting check", allow_reserved=True)
            if page:
                item["description_match_pct"] = description_match_score(page.text, self.job.description)
                # Keep the link label score unless the page title contains an exact phrase match.
                if contains_name(page.title, self.job.title):
                    item["title_match_score"] = 1.0
                    item["title_match_pct"] = 100.0
        ranked = sorted(
            self.job_candidates.values(),
            key=lambda item: (item["description_match_pct"] or 0.0, item["title_match_pct"]),
            reverse=True,
        )
        best = ranked[0]
        desc_pct = best["description_match_pct"]
        title_pct = best["title_match_pct"]
        if desc_pct is not None and desc_pct >= 50.0:
            status = "exact_match"
        elif title_pct >= 90.0 and desc_pct is not None and desc_pct >= 30.0:
            status = "exact_match"
        elif (desc_pct is not None and desc_pct >= 20.0) or (desc_pct is None and title_pct >= 60.0):
            status = "possible_match"
        else:
            status = "not_found_on_board"
        self.result["job_match_status"] = status
        self.result["title_match_pct"] = title_pct
        self.result["description_match_pct"] = desc_pct
        if status in {"exact_match", "possible_match"}:
            self.result["job_application_url"] = best["url"]
        self.result["similar_jobs"] = [
            {
                "url": item["url"],
                "title": item["title"],
                "title_match_pct": item["title_match_pct"],
                "description_match_pct": item["description_match_pct"],
            }
            for item in ranked[:5]
        ]

    def verify_board(self, page, candidate):
        board = board_from_observed(page.url)
        board_page = page if page.url.rstrip("/") == board else self.inspect(board, "ATS board")
        if not board_page or hostname(board_page.url) != hostname(page.url):
            return None
        for link, label in board_page.links:
            if board_from_observed(link).rstrip("/") == board.rstrip("/") and link.rstrip("/") != board.rstrip("/"):
                self.track_job_link(link, label)
        slug = urlsplit(board_page.url).path.strip("/").split("/")[0]
        same_name_slug = normalized(slug).replace(" ", "") == normalized(self.job.company).replace(" ", "")
        official_backlink = bool(self.website) and any(
            same_site(link, self.website) for link, _ in board_page.links
        )
        identity = contains_name(board_page.title, self.job.company) or (
            contains_name(board_page.text[:6000], self.job.company)
            and (same_name_slug or official_backlink or bool(candidate.parent))
        )
        role = (contains_name(board_page.text, self.job.title) or any(
            title_matches(label, self.job.title) for _, label in board_page.links if label
        ))
        linked_role = title_matches(page.title + " " + page.text[:4000], self.job.title)
        trusted_path = candidate.source == "crawler application link" or bool(candidate.parent)
        listed_roles = {
            link for link, _ in board_page.links
            if board_from_observed(link).rstrip("/") == board.rstrip("/") and
            len(urlsplit(link).path.strip("/").split("/")) > 1
        }
        independent_board = len(listed_roles) >= 2 and (
            official_backlink or bool(candidate.parent)
        )
        if not identity or not (role or (trusted_path and linked_role) or independent_board):
            detail = ("Employer identity was not established" if not identity else
                      "No matching role or official link to a populated board was found")
            self.record("board_verification", "rejected", board_page.url, detail)
            return None
        self.record("board_verification", "verified", board_page.url)
        if linked_role and page.url.rstrip("/") != board:
            self.result["job_application_url"] = page.url
            self.track_job_link(page.url, page.title or self.job.title)
        return {
            "source": candidate.source, "url": board_page.url, "redirects": page.redirects,
            "detail": (
                "Reachable ATS board identifies employer and matching role"
                if role
                else "Employer board verified independently of the individual posting"
            ),
            "via": candidate.observed_url or candidate.parent or candidate.url,
            "retrieval_method": board_page.method,
            "role_verified": role,
        }

    def inspect_careers(self, page, candidate, queue):
        if not self.website or not same_site(page.url, self.website):
            return None
        careers = CAREERS.search(page.title + " " + urlsplit(page.url).path)
        if careers and careers_index(page.url):
            self.result["careers_page_url"] = self.result["careers_page_url"] or page.url
            self.result["evidence"].append({
                "source": candidate.source, "url": page.url, "redirects": page.redirects,
                "detail": "Official-site careers page",
            })
        role_links = set()
        for link, label in page.links:
            target = https_url(link)
            if not target:
                continue
            if same_site(target, self.website) and (
                any(segment in urlsplit(target).path.lower()
                    for segment in ("/jobs/", "/positions/", "/roles/", "/openings/"))
                or (careers_index(page.url) and re.search(
                    r"engineer|manager|analyst|scientist|designer|director|developer|recruiter|"
                    r"specialist|associate|lead|intern|consultant|executive|architect|sales",
                    label, re.I
                ) and not careers_index(target, label))
            ):
                role_links.add(target)
                self.track_job_link(target, label)
            if is_ats(target) or (
                same_site(target, self.website)
                and (careers_index(target, label) or title_matches(label, self.job.title))
            ):
                queue.append(Candidate(target, "official-site link", page.url).for_board())
        role_match = title_matches(page.text, self.job.title)
        if (careers_index(page.url) and len(role_links) >= 2
                and contains_name(page.title + " " + page.text[:5000], self.job.company)):
            return {
                "source": candidate.source, "url": page.url, "redirects": page.redirects,
                "role_verified": role_match,
                "detail": (
                    "Official careers listing contains multiple roles and matching title"
                    if role_match
                    else "Official careers listing verified with multiple live roles (exact posting not on page 1)"
                ),
            }
        return None

    def run(self):
        home = self.verify_website()
        candidates = self.find_candidates(home)
        self.recover_website(candidates)
        # Inspect each observed board once, collapsing Workday locale duplicates.
        candidates = [candidate.for_board() for candidate in candidates]
        unique = {}
        for candidate in reversed(candidates):
            unique[board_dedupe_key(candidate.url)] = candidate
        ordered_keys = list(dict.fromkeys(board_dedupe_key(c.url) for c in candidates))
        urls = [unique[k].url for k in ordered_keys]
        key_for_url = {unique[k].url: k for k in ordered_keys}
        self.candidates_discovered = len(urls)
        self.emit("stage", stage="ranking", message=f"Found {len(urls)} candidate URL(s); ranking before inspection...")
        try:
            ordered = self.ranker.rank(self.job, urls)
        except ProviderError as exc:
            self.result["warnings"].append(str(exc))
            ordered = urls
        # Prefer board URLs and official indexes after model ranking.
        ordered = sorted(ordered, key=lambda url: (
            0 if is_ats(url) and unique[key_for_url[url]].parent else
            1 if is_ats(url) else 2 if careers_index(url) else 3
        ))
        queue = [unique[key_for_url[url]] for url in ordered[:18]]
        seen = set()
        verified = {}
        self.emit("stage", stage="verify", message=f"Inspecting up to {self.page_limit} unique pages (max {self.queue_step_limit} queue pops)...")
        for _ in range(self.queue_step_limit):
            if not queue:
                break
            candidate = queue.pop(0)
            self.queue_steps += 1
            url = https_url(candidate.url)
            dedupe = board_dedupe_key(url) if url else ""
            if not url or dedupe in seen:
                continue
            seen.add(dedupe)
            if (not is_ats(url) and not (self.website and same_site(url, self.website))
                    and candidate.source != "crawler application link"):
                continue
            page = self.inspect(url, candidate.source)
            if not page:
                continue
            if board_from_observed(page.url):
                proof = self.verify_board(page, candidate)
            else:
                proof = self.inspect_careers(page, candidate, queue)
            if proof:
                key = board_dedupe_key(proof["url"])
                if key not in verified or not urlsplit(proof["url"]).query:
                    verified[key] = proof
        if queue:
            self.record("discovery", "limit_reached", detail="Candidate inspection limit reached")
        if verified:
            best_board = next(iter(verified.values()))["url"]
            self.evaluate_job_candidates(best_board)
        elif self.website:
            self.evaluate_job_candidates(self.website)
        self.result["stats"] = self.snapshot_stats()
        if len(verified) > 1:
            def board_rank(item):
                url = item[1]["url"]
                parts = urlsplit(url)
                host = hostname(url)
                path = parts.path.lower().rstrip("/")
                is_localized = bool(re.match(r"^/(?:[a-z]{2}(?:-[a-z]{2})?)/", path + "/"))
                is_general_ats = is_ats(url) and ("search" in path or "jobs" in path or "careers" in path)
                is_subdomain = bool(self.website) and host != hostname(self.website) and same_site(url, self.website)
                return (
                    0 if is_ats(url) else 1,
                    0 if is_general_ats else 1,
                    0 if not is_localized else 1,
                    0 if not is_subdomain else 1,
                    len(path),
                    url,
                )

            all_same_company = all(
                is_ats(v["url"]) or (bool(self.website) and same_site(v["url"], self.website))
                for v in verified.values()
            )
            ats_verified = {k: v for k, v in verified.items() if is_ats(v["url"])}
            if len(ats_verified) == 1 or all_same_company:
                ranked_items = sorted(verified.items(), key=board_rank)
                chosen_key, proof = ranked_items[0]
                alternatives = [v["url"].rstrip("/") for k, v in ranked_items[1:]]
                board = proof["url"].rstrip("/")
                confidence = "medium" if self.job.closed or proof.get("role_verified") is False else "high"
                self.result.update(
                    status="found", confidence=confidence, company_jobs_list_url=board,
                    alternative_boards=alternatives,
                )
                self.result["evidence"].extend(verified.values())
                self.result["reason"] = (
                    f"Multiple pages on the employer's site/ATS passed verification; selected {board} as primary."
                )
                return self.result
        if len(verified) == 1:
            proof = next(iter(verified.values()))
            board = proof["url"].rstrip("/")
            confidence = "medium" if self.job.closed or proof.get("role_verified") is False else "high"
            self.result.update(status="found", confidence=confidence, company_jobs_list_url=board)
            self.result["evidence"].append(proof)
            self.result["reason"] = "A reachable employer jobs board was verified."
        elif len(verified) > 1:
            alternatives = [v["url"].rstrip("/") for v in verified.values()]
            self.result.update(status="ambiguous", confidence="low", alternative_boards=alternatives)
            self.result["evidence"].extend(verified.values())
            self.result["reason"] = (
                f"Multiple employer boards ({len(alternatives)}) passed verification with no single primary ATS board."
            )
        else:
            failures = [
                a for a in self.trace
                if a["outcome"] in {"failed", "rejected", "unverified", "scope_blocked", "limit_reached"}
                and not (a["outcome"] == "failed" and a.get("url") in self.recovered_urls)
            ]
            fetched = sum(1 for a in self.trace if a["stage"] == "page" and a["outcome"] == "retrieved")
            failed_pages = sum(
                1 for a in self.trace
                if a["stage"] in {"page", "extract", "render"} and a["outcome"] == "failed"
                and a.get("url") not in self.recovered_urls
            )
            rejected_boards = sum(1 for a in self.trace if a["stage"] == "board_verification" and a["outcome"] == "rejected")
            if any(a["outcome"] == "scope_blocked" for a in failures):
                category, detail = "network_scope", "A destination was outside the approved network scope."
            elif any(a["outcome"] == "rejected" for a in failures):
                category, detail = "identity_unverified", (
                    f"Candidate boards ({rejected_boards}) lacked sufficient employer or listing evidence."
                )
            elif any(a["outcome"] == "failed" for a in failures):
                category, detail = "navigation_blocked", (
                    f"One or more pages or provider requests could not be retrieved ({failed_pages} failed)."
                )
            elif any(a["outcome"] == "limit_reached" for a in failures):
                category, detail = "budget_exhausted", (
                    f"Page/candidate inspection limit reached after retrieving {fetched} page(s) without verifying a board."
                )
            else:
                category, detail = "no_board_discovered", (
                    f"Search and navigation retrieved {fetched} page(s) but did not reveal a verifiable board."
                )
            self.result["failure_category"] = category
            self.result["reason"] = ("The LinkedIn posting is closed. " if self.job.closed else "") + detail
        return self.result
