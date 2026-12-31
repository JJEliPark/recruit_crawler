"""Unit tests for RobotsTxtGuard."""

from __future__ import annotations

import unittest

from recruit_crawler.compliance.robots import RobotsTxtGuard


class RobotsTxtGuardTests(unittest.IsolatedAsyncioTestCase):
    async def test_allow_disallow_crawl_delay_and_caching(self) -> None:
        calls = 0

        async def fetcher(url: str) -> tuple[int, str]:
            nonlocal calls
            calls += 1
            return (
                200,
                "User-agent: *\nDisallow: /admin/\nAllow: /jobs\nCrawl-delay: 0.5\n",
            )

        guard = RobotsTxtGuard()
        allowed_jobs, delay = await guard.check("https://example.test/jobs", "TestBot/1.0", fetcher)
        allowed_admin, delay_admin = await guard.check(
            "https://example.test/admin/secret",
            "TestBot/1.0",
            fetcher,
        )

        self.assertTrue(allowed_jobs)
        self.assertFalse(allowed_admin)
        self.assertEqual(delay, 0.5)
        self.assertEqual(delay_admin, 0.5)
        self.assertEqual(calls, 1)

    async def test_404_allows_all(self) -> None:
        async def fetcher(url: str) -> tuple[int, str]:
            return (404, "Not Found")

        guard = RobotsTxtGuard()
        allowed, delay = await guard.check(
            "https://missing-robots.test/jobs",
            "TestBot/1.0",
            fetcher,
        )
        self.assertTrue(allowed)
        self.assertIsNone(delay)

    async def test_5xx_and_429_and_exception_fail_closed(self) -> None:
        async def fetch_500(url: str) -> tuple[int, str]:
            return (500, "Server Error")

        async def fetch_429(url: str) -> tuple[int, str]:
            return (429, "Too Many Requests")

        async def fetch_boom(url: str) -> tuple[int, str]:
            raise ConnectionError("network down")

        guard = RobotsTxtGuard(fail_closed=True)
        self.assertFalse((await guard.check("https://s500.test/jobs", "Bot", fetch_500))[0])
        self.assertFalse((await guard.check("https://s429.test/jobs", "Bot", fetch_429))[0])
        self.assertFalse((await guard.check("https://boom.test/jobs", "Bot", fetch_boom))[0])


if __name__ == "__main__":
    unittest.main()
