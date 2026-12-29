"""Fixture-based unit tests for all connectors and parsers."""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

from recruit_crawler.connectors.greenhouse import GreenhousePublicConnector
from recruit_crawler.connectors.lever import LeverPublicConnector
from recruit_crawler.connectors.public_data_openapi import PublicDataOpenApiConnector
from recruit_crawler.connectors.rss import RssJobConnector
from recruit_crawler.connectors.sandbox_html import SandboxHtmlConnector
from recruit_crawler.core.exceptions import ConnectorConfigError, ParseError
from recruit_crawler.core.models import EmploymentType

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


class ConnectorsAndParsersTests(unittest.TestCase):
    def test_sandbox_html_fixture_and_parse_error(self) -> None:
        html = (FIXTURES / "sample_jobs.html").read_text(encoding="utf-8")
        connector = SandboxHtmlConnector("fx_html", start_url="http://sandbox.test/jobs?page=1")
        records, next_url = connector.extract_records(html, "http://sandbox.test/jobs?page=1")
        self.assertEqual(len(records), 2)
        self.assertEqual(next_url, "http://sandbox.test/jobs?page=2")

        posting = connector.parse(records[0])
        self.assertEqual(posting.external_id, "fx-1")
        self.assertEqual(posting.employment_type, EmploymentType.FULL_TIME)
        self.assertEqual(str(posting.url), "http://sandbox.test/jobs/fx-1")

        with self.assertRaises(ParseError):
            connector.parse(records[1])

    def test_rss_and_atom_fixtures(self) -> None:
        connector = RssJobConnector("fx_rss", feed_url="https://example.invalid/feed.xml")
        rss_xml = (FIXTURES / "sample_feed.xml").read_text(encoding="utf-8")
        rss_records = connector.extract_records(rss_xml, "https://example.invalid/feed.xml")
        self.assertEqual(len(rss_records), 1)
        rss_posting = connector.parse(rss_records[0])
        self.assertEqual(rss_posting.title, "Platform SRE")
        self.assertEqual(rss_posting.company, "Fixture Studio")

        atom_xml = (FIXTURES / "sample_atom.xml").read_text(encoding="utf-8")
        atom_records = connector.extract_records(atom_xml, "https://example.invalid/atom.xml")
        self.assertEqual(len(atom_records), 1)
        atom_posting = connector.parse(atom_records[0])
        self.assertEqual(atom_posting.title, "Data Analyst")
        self.assertIn("analytics", atom_posting.tags)

    def test_greenhouse_fixture(self) -> None:
        data = json.loads((FIXTURES / "sample_greenhouse.json").read_text(encoding="utf-8"))
        connector = GreenhousePublicConnector("fx_gh", board_token="acme", company_name="Acme")
        records = connector.extract_records(data, connector.endpoint_url)
        self.assertEqual(len(records), 1)
        posting = connector.parse(records[0])
        self.assertEqual(posting.company, "Acme")
        self.assertEqual(posting.department, "Infra")

    def test_lever_fixture(self) -> None:
        data = json.loads((FIXTURES / "sample_lever.json").read_text(encoding="utf-8"))
        connector = LeverPublicConnector("fx_lv", company="acme", company_name="Acme")
        records = connector.extract_records(data, connector.endpoint_url)
        self.assertEqual(len(records), 1)
        posting = connector.parse(records[0])
        self.assertEqual(posting.employment_type, EmploymentType.FULL_TIME)
        self.assertEqual(posting.posted_at, "2025-12-24")

    def test_public_data_openapi_single_item_envelope_and_missing_key(self) -> None:
        data = json.loads((FIXTURES / "sample_public_data.json").read_text(encoding="utf-8"))
        from recruit_crawler.connectors.public_data_openapi import _extract_items_and_total

        items, total = _extract_items_and_total(data)
        self.assertEqual(total, 1)
        self.assertEqual(len(items), 1)

        env_name = "TEST_MISSING_PUBLIC_DATA_KEY_XYZ"
        os.environ.pop(env_name, None)
        connector = PublicDataOpenApiConnector("fx_pd", api_key_env=env_name)
        with self.assertRaises(ConnectorConfigError):
            connector._resolve_api_key()

        from recruit_crawler.core.models import RawRecord

        posting = connector.parse(
            RawRecord(source="fx_pd", external_id="PD-100", payload=items[0], source_url="https://api.test")
        )
        self.assertEqual(posting.company, "한국테스트기관")
        self.assertEqual(posting.posted_at, "2026-12-01")
        self.assertEqual(posting.expires_at, "2026-12-31")
        self.assertEqual(posting.employment_type, EmploymentType.FULL_TIME)


if __name__ == "__main__":
    unittest.main()
