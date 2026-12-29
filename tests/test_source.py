import unittest
from types import SimpleNamespace

from product2.agent import SourceAgent
from product2.models import Job
from product2.urls import board_from_observed, contains_name, linkedin_id, title_matches
from product2.web import Page, PageParser


class SourceTests(unittest.TestCase):
    def test_linkedin_url_validation(self):
        self.assertEqual(linkedin_id("https://www.linkedin.com/jobs/view/4427787182/"), "4427787182")
        self.assertEqual(linkedin_id("https://uk.linkedin.com/jobs/view/engineer-at-harvey-4427787182"), "4427787182")
        for url in ("https://linkedin.com.evil.test/jobs/view/123", "http://linkedin.com/jobs/view/123",
                    "https://linkedin.com@evil.test/jobs/view/123", "https://linkedin.com/company/harvey"):
            with self.assertRaises(ValueError):
                linkedin_id(url)

    def test_board_only_from_observed_ats(self):
        self.assertEqual(board_from_observed("https://jobs.ashbyhq.com/harvey/abc/application"),
                         "https://jobs.ashbyhq.com/harvey")
        self.assertEqual(board_from_observed("https://example.com/harvey"), "")
        self.assertEqual(board_from_observed("https://boards.greenhouse.io/embed/job_app"), "")

    def test_matching(self):
        self.assertTrue(contains_name("Careers at Harvey", "Harvey"))
        self.assertFalse(contains_name("Harveyshire", "Harvey"))
        self.assertTrue(title_matches("Senior AI Engineer - London", "Senior AI Engineer"))

    def test_page_parser(self):
        p = PageParser("https://example.com/")
        p.feed('<title>Careers</title><script>secret</script><a href="/jobs">Open roles</a>')
        self.assertEqual(p.links, [("https://example.com/jobs", "Open roles")])
        self.assertNotIn("secret", p.words)

    def test_discovery_follows_official_role_to_ats(self):
        # Local fixtures exercise control flow only and are never evaluation results.
        url = "https://www.linkedin.com/jobs/view/123"
        job = Job(url, "123", "AI Engineer", "Example Co", None,
                  "https://example.com/", "London", False, None)
        pages = {
            "https://example.com/": Page("https://example.com/", [], "Example Co",
                "Example Co", [("https://example.com/careers", "Careers")]),
            "https://example.com/careers": Page("https://example.com/careers", [], "Careers",
                "Example Co careers", [("https://example.com/jobs/123", "AI Engineer")]),
            "https://example.com/jobs/123": Page("https://example.com/jobs/123", [], "AI Engineer",
                "AI Engineer", [("https://jobs.ashbyhq.com/example/role", "Apply")]),
            "https://jobs.ashbyhq.com/example/role": Page("https://jobs.ashbyhq.com/example/role",
                [], "AI Engineer at Example Co", "Example Co AI Engineer", []),
            "https://jobs.ashbyhq.com/example": Page("https://jobs.ashbyhq.com/example",
                [], "Careers at Example Co", "Example Co AI Engineer", []),
        }
        from product2.web import PageError

        def fake_fetch(target):
            if target in pages:
                return pages[target]
            raise PageError("Not mocked")

        agent = SourceAgent(SimpleNamespace(), crawler=SimpleNamespace(extract=lambda _: job),
            search=SimpleNamespace(search=lambda *_, **__: []), fetch=fake_fetch,
            ranker=SimpleNamespace(rank=lambda _, urls: urls))
        result = agent.run(url)
        self.assertEqual(result["status"], "found")
        self.assertEqual(result["company_jobs_list_url"], "https://jobs.ashbyhq.com/example")
        self.assertTrue(result["evidence"])

    def test_search_lead_without_identity_is_not_success(self):
        job = Job("https://linkedin.com/jobs/view/123", "123", "AI Engineer", "Example Co",
                  None, None, None, None, None)
        agent = SourceAgent(SimpleNamespace(), crawler=SimpleNamespace(extract=lambda _: job),
            search=SimpleNamespace(search=lambda _: [{"url": "https://jobs.ashbyhq.com/other"}]),
            fetch=lambda url: Page(url, [], "Other Company", "AI Engineer", []),
            ranker=SimpleNamespace(rank=lambda _, urls: urls))
        self.assertEqual(agent.run(job.linkedin_url)["status"], "not_found")

    def test_closed_job_can_resolve_independently_verified_board(self):
        job = Job("https://linkedin.com/jobs/view/123", "123", "Old Role", "Example Co",
                  None, "https://example.com/", None, True, None)
        board = "https://jobs.ashbyhq.com/example"
        home = Page("https://example.com/", [], "Example Co", "Example Co", [])
        shell = Page(board, [board], "Example Co Jobs", "Jobs", [])
        extracted = Page(board, [], "Example Co Jobs", "Open positions", [
            (board + "/one", "Engineer"), (board + "/two", "Designer"),
            ("https://example.com/", "Company"),
        ], "tavily_extract")
        search = SimpleNamespace(
            search=lambda *_, **__: [{"url": board}],
            extract_page=lambda url: extracted if url == board else home,
        )
        agent = SourceAgent(
            SimpleNamespace(), crawler=SimpleNamespace(extract=lambda _: job), search=search,
            fetch=lambda url: home if url == home.url else shell,
            ranker=SimpleNamespace(rank=lambda _, urls: urls),
        )
        result = agent.run(job.linkedin_url)
        self.assertEqual(result["status"], "found")
        self.assertTrue(result["job"]["closed"])
        self.assertEqual(result["company_jobs_list_url"], board)
        self.assertEqual(result["confidence"], "medium")

    def test_short_exact_brand_and_localized_careers(self):
        from product2.urls import board_brand_matches, careers_index, company_domain_matches

        self.assertTrue(company_domain_matches("https://trm.com/", "TRM"))
        self.assertFalse(company_domain_matches("https://trmlabs.com/", "TRM"))
        self.assertTrue(company_domain_matches("https://www.veerteq.com/", "VeeRteq Solutions LLC"))
        self.assertTrue(contains_name("Welcome to VeeRteq", "VeeRteq Solutions LLC"))
        self.assertTrue(board_brand_matches("https://jobs.ashbyhq.com/abc", "ABC"))
        self.assertTrue(careers_index("https://example.de/karriere"))
        self.assertTrue(careers_index("https://example.fr/carrieres"))

    def test_prefers_single_ats_board_over_wrapper_careers_page(self):
        url = "https://www.linkedin.com/jobs/view/123"
        job = Job(url, "123", "AI Engineer", "Example Co", None,
                  "https://example.com/", "London", False, None)
        careers = "https://example.com/careers"
        board = "https://jobs.ashbyhq.com/example"
        pages = {
            "https://example.com/": Page("https://example.com/", [], "Example Co",
                "Example Co", [(careers, "Careers"), (board, "Open roles")]),
            careers: Page(careers, [], "Careers at Example Co",
                "Example Co AI Engineer open roles", [
                    ("https://example.com/jobs/1", "AI Engineer"),
                    ("https://example.com/jobs/2", "Data Analyst"),
                ]),
            board: Page(board, [], "Jobs at Example Co",
                "Example Co AI Engineer", [(board + "/1", "AI Engineer"), (board + "/2", "Designer")]),
        }
        from product2.web import PageError

        def fake_fetch(target):
            if target in pages:
                return pages[target]
            raise PageError("Not mocked")

        agent = SourceAgent(SimpleNamespace(), crawler=SimpleNamespace(extract=lambda _: job),
            search=SimpleNamespace(search=lambda *_, **__: []), fetch=fake_fetch,
            ranker=SimpleNamespace(rank=lambda _, urls: urls))
        result = agent.run(url)
        self.assertEqual(result["status"], "found")
        self.assertEqual(result["company_jobs_list_url"], board)
        self.assertEqual(result["alternative_boards"], [careers])

    def test_budget_exhausted_failure_category(self):
        from product2.discovery import DiscoverySession

        job = Job("https://www.linkedin.com/jobs/view/123", "123", "Engineer", "Example Co",
                  None, None, None, False, None)
        result = {
            "input_linkedin_url": job.linkedin_url, "job": job.to_dict(),
            "official_company_website": None, "careers_page_url": None,
            "company_jobs_list_url": None, "job_application_url": None,
            "status": "not_found", "confidence": "low", "evidence": [], "warnings": [],
        }
        session = DiscoverySession(
            job,
            SimpleNamespace(search=lambda _: []),
            SimpleNamespace(rank=lambda _, urls: urls),
            lambda url: Page(url, [], "Example", "Example", []),
            result,
        )
        session.record("page", "limit_reached", "https://example.com/1", "Budget exhausted")
        session.find_candidates = lambda _: []
        out = session.run()
        self.assertEqual(out["status"], "not_found")
        self.assertEqual(out["failure_category"], "budget_exhausted")

    def test_description_extraction_and_matching(self):
        from product2.crawler import ApifyProvider
        from product2.urls import description_matches

        desc = (
            "We need a PySpark, Snowflake, Airflow, Terraform, and Kubernetes specialist "
            "to architect streaming Kafka pipelines and dbt transformations."
        )
        job = ApifyProvider.normalize(
            {"title": "Data Engineer", "company": "Acme Corp", "descriptionText": desc},
            "https://www.linkedin.com/jobs/view/123",
            "123",
        )
        self.assertEqual(job.description, desc)
        self.assertTrue(
            description_matches(
                "Join Acme to own PySpark, Snowflake, Airflow, Terraform, and Kafka workloads.",
                job.description,
            )
        )
        self.assertFalse(
            description_matches("Retail store cashier opening in downtown Boston.", job.description)
        )

    def test_spa_company_homepage_falls_back_to_tavily_extract(self):
        from product2.discovery import DiscoverySession

        job = Job(
            "https://www.linkedin.com/jobs/view/123", "123", "Data Analyst", "Superworq",
            None, "https://superworq.com/", "United States", False, None,
        )
        result = {
            "input_linkedin_url": job.linkedin_url, "job": job.to_dict(),
            "official_company_website": None, "careers_page_url": None,
            "company_jobs_list_url": None, "job_application_url": None,
            "status": "not_found", "confidence": "low", "evidence": [], "warnings": [],
        }
        shell = Page("https://superworq.com/", [], "Superworq", "Superworq", [])
        extracted = Page(
            "https://superworq.com/", [], "Superworq", "Superworq IT Consulting & Staffing",
            [("https://superworq.com/jobs", "Jobs")], "tavily_extract",
        )
        extract_calls = []

        def fake_extract(url):
            extract_calls.append(url)
            return extracted

        session = DiscoverySession(
            job,
            SimpleNamespace(search=lambda *_, **__: [], extract_page=fake_extract),
            SimpleNamespace(rank=lambda _, urls: urls),
            lambda url: shell,
            result,
        )
        home = session.verify_website()
        self.assertIsNotNone(home)
        self.assertEqual(extract_calls, ["https://superworq.com/"])
        self.assertEqual(home.method, "tavily_extract")

    def test_workday_dedupe_canonical_url_and_job_matching_scores(self):
        from product2.urls import (
            board_dedupe_key,
            canonical_linkedin_url,
            description_match_score,
            title_match_score,
        )

        self.assertEqual(
            board_dedupe_key("https://kla.wd1.myworkdayjobs.com/en-US/Search"),
            board_dedupe_key("https://kla.wd1.myworkdayjobs.com/Search"),
        )
        self.assertEqual(
            canonical_linkedin_url("https://www.linkedin.com/jobs/view/freelance-web-developer-4502876700/"),
            "https://www.linkedin.com/jobs/view/4502876700/",
        )
        self.assertGreaterEqual(title_match_score("Data Analyst - Principal", "Data Analyst"), 0.5)
        score = description_match_score(
            "PySpark Snowflake Airflow Terraform Kafka pipelines",
            "We need a PySpark, Snowflake, Airflow, Terraform, and Kubernetes specialist for Kafka pipelines.",
        )
        self.assertIsNotNone(score)
        self.assertGreater(score, 50.0)

    def test_scrapingbee_renderer_blocks_braintrust_and_hides_key(self):
        from product2.renderer import ScrapingBeeRenderer
        from product2.web import PageError

        renderer = ScrapingBeeRenderer(SimpleNamespace(scrapingbee_key="super-secret-key"))
        with self.assertRaises(PageError) as ctx:
            renderer.render_page("https://api.braintrust.dev/endpoint")
        self.assertNotIn("super-secret-key", str(ctx.exception))

    def test_scrapingdog_unwrap_and_chained_crawler(self):
        from product2.crawler import ChainedCrawler, ScrapingdogProvider, unwrap_linkedin_apply_url

        wrapped = (
            "https://www.linkedin.com/jobs/view/externalApply/216753"
            "?url=https%3A%2F%2Fjobs.ea.com%2Fen_US%2Fcareers%2FJobDetail%2FSenior-Brand-Designer%2F216753"
        )
        self.assertEqual(
            unwrap_linkedin_apply_url(wrapped),
            "https://jobs.ea.com/en_US/careers/JobDetail/Senior-Brand-Designer/216753",
        )
        dog_job = ScrapingdogProvider.normalize(
            {
                "job_position": "Senior Brand Designer",
                "company_name": "Electronic Arts",
                "job_location": "Redwood City, CA",
                "job_apply_link": wrapped,
                "job_description": "Design brand campaigns.",
            },
            "https://www.linkedin.com/jobs/view/216753/",
            "216753",
        )
        self.assertEqual(
            dog_job.external_apply_url,
            "https://jobs.ea.com/en_US/careers/JobDetail/Senior-Brand-Designer/216753",
        )
        apify_job = Job(
            "https://www.linkedin.com/jobs/view/216753/", "216753",
            "Senior Brand Designer", "Electronic Arts",
            "https://www.linkedin.com/company/electronic-arts",
            "https://www.ea.com/", "Redwood City, CA", False, None, "Full desc",
        )
        chained = ChainedCrawler(
            SimpleNamespace(),
            apify=SimpleNamespace(extract=lambda _: apify_job),
            scrapingdog=SimpleNamespace(enabled=True, extract=lambda _: dog_job),
        )
        merged = chained.extract(apify_job.linkedin_url)
        self.assertEqual(merged.company_website, "https://www.ea.com/")
        self.assertEqual(merged.closed, False)
        self.assertEqual(
            merged.external_apply_url,
            "https://jobs.ea.com/en_US/careers/JobDetail/Senior-Brand-Designer/216753",
        )


if __name__ == "__main__":
    unittest.main()
