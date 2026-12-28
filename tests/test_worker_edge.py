import unittest
from pathlib import Path

class PlaylistWorkerContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.worker = (Path(__file__).resolve().parents[1] / "worker.js").read_text(encoding="utf-8")

    def test_live_and_sports_routes_have_legacy_aliases(self):
        for route in ("/live.m3u", "/JIEGEX-IPTV.m3u"):
            self.assertIn(f'"{route}": "JIEGEX-IPTV.m3u"', self.worker)
        for route in ("/sports.m3u", "/VELA-SPORTS.m3u"):
            self.assertIn(f'"{route}": "VELA-SPORTS.m3u"', self.worker)

    def test_cors_and_read_only_methods_are_explicit(self):
        self.assertIn('"Access-Control-Allow-Origin": "*"', self.worker)
        self.assertIn('"Access-Control-Allow-Methods": "GET, HEAD, OPTIONS"', self.worker)
        self.assertIn("X-Upstream-Raw-Status", self.worker)
        self.assertIn("X-Upstream-Jsdelivr-Error", self.worker)
        self.assertIn('request.method === "OPTIONS"', self.worker)
        self.assertIn('["GET", "HEAD"].includes(request.method)', self.worker)

    def test_github_raw_is_primary_and_jsdelivr_is_mirror(self):
        self.assertIn("https://raw.githubusercontent.com/jiegex/jieiptv/${revision}/", self.worker)
        self.assertIn("https://cdn.jsdelivr.net/gh/jiegex/jieiptv@${revision}/", self.worker)
        self.assertNotIn("jieiptv@main/", self.worker)
        self.assertIn('351a8a169970daf4072ac2adf699737a01d49669', self.worker)
        self.assertNotIn('/commits/main', self.worker)

    def test_only_complete_m3u_is_cached_and_served(self):
        self.assertIn("function isValidM3u(body)", self.worker)
        self.assertIn('text.startsWith("#EXTM3U")', self.worker)
        self.assertIn("/^#EXTINF:/m.test(text)", self.worker)
        self.assertIn("await cache?.put(cacheKey, fresh.clone())", self.worker)

    def test_upstream_failure_uses_last_known_good_cache_with_cors(self):
        self.assertIn("if (cached)", self.worker)
        self.assertIn("Object.entries(CORS)", self.worker)
        self.assertIn('headers.set("X-VELA-Stale", "1")', self.worker)
        self.assertIn('headers.set("X-VELA-Source", "edge-stale-fallback")', self.worker)

    def test_missing_cache_returns_embedded_baseline(self):
        self.assertIn("LIVE_PLAYLIST_BASELINE", self.worker)
        self.assertIn("SPORTS_PLAYLIST_BASELINE", self.worker)
        self.assertIn('"X-VELA-Source": "embedded-baseline"', self.worker)
        self.assertIn("status: 200", self.worker)
        self.assertNotIn("status: 502", self.worker)

    def test_unknown_paths_return_cors_aware_404_without_static_assets(self):
        self.assertIn('responseWithVersion("Not Found", 404, env', self.worker)
        self.assertNotIn("env.ASSETS.fetch(request)", self.worker)

    def test_cache_read_and_write_failures_are_best_effort(self):
        self.assertIn("cached = await cache.match(cacheKey)", self.worker)
        self.assertIn("await cache?.put(cacheKey, fresh.clone())", self.worker)
        self.assertIn("Edge cache is best-effort", self.worker)
        self.assertIn("cache write failure must not turn a valid upstream response into an error", self.worker)

    def test_upstream_requests_have_bounded_timeout(self):
        self.assertIn("new AbortController()", self.worker)
        self.assertIn("setTimeout(() => controller.abort(), this.timeoutMs)", self.worker)
        self.assertIn("clearTimeout(timeoutId)", self.worker)
        self.assertNotIn("AbortSignal.timeout(", self.worker)
        self.assertIn("timeoutMs = 8000", self.worker)

if __name__ == "__main__":
    unittest.main()
