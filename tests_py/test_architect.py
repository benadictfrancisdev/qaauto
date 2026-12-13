from __future__ import annotations

import unittest

from qa_studio.models import Application, DiscoveredPage, DiscoveryRecord
from qa_studio.test_architect import generate_rule_based, generate_test_cases


class RuleBasedGeneratorTests(unittest.TestCase):
    def test_generates_a_baseline_case_for_every_captured_page(self):
        pages = [
            DiscoveredPage(
                url=f"http://127.0.0.1:8000/page-{index}",
                path=f"/page-{index}",
                title=f"Page {index}",
                headings=[f"Heading {index}"],
                visible_text=f"Content for page {index}",
            )
            for index in range(10)
        ]
        discovery = DiscoveryRecord(
            id="discovery-id",
            application_id="application-id",
            status="completed",
            provider="playwright-fallback",
            pages=pages,
            started_at="2026-12-13T00:00:00Z",
        )

        cases = generate_rule_based(discovery)

        self.assertEqual(len(cases), 10)
        self.assertEqual(
            {step.path for case in cases for step in case.steps if step.type == "navigate"},
            {f"/page-{index}" for index in range(10)},
        )

    def test_fragment_routes_keep_matching_discovery_evidence(self):
        app = Application(
            id="application-id",
            name="Local app",
            base_url="http://127.0.0.1:8000/",
            allowed_origins=["http://127.0.0.1:8000"],
            environment="development",
            created_at="2026-12-13T00:00:00Z",
            updated_at="2026-12-13T00:00:00Z",
        )
        discovery = DiscoveryRecord(
            id="discovery-id",
            application_id=app.id,
            status="completed",
            provider="playwright-fallback",
            pages=[
                DiscoveredPage(
                    url="http://127.0.0.1:8000/#/dashboard",
                    path="/#/dashboard",
                    title="Dashboard",
                    headings=["Dashboard"],
                    visible_text="Dashboard",
                )
            ],
            started_at="2026-12-13T00:00:00Z",
        )

        cases = generate_test_cases(app, discovery, force_rules=True)

        self.assertEqual(len(cases), 1)
        self.assertEqual(cases[0].source_evidence[0].path, "/#/dashboard")


if __name__ == "__main__":
    unittest.main()
