import ast
import unittest
from pathlib import Path

import check


class FrameAuditAndTxtFeedTest(unittest.TestCase):
    def test_frame_audit_script_parses_as_valid_python(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "scripts" / "audit_stream_frames.py").read_text(encoding="utf-8")
        ast.parse(source)

    def test_plain_txt_source_feed_is_accepted_but_error_page_is_rejected(self):
        body = "央视,#genre#\n北京卫视,https://one.example/bjwshd.m3u8\n"
        self.assertTrue(check.is_source_body("https://example.com/channels.txt", body))
        self.assertFalse(check.is_source_body("https://example.com/channels.txt", "Access Denied"))
        self.assertFalse(check.is_source_body("https://example.com/channels.m3u8", body))

    def test_simple_txt_source_parser_extracts_channel_url(self):
        seen, candidates = set(), []
        check.parse_text_source("北京卫视,https://one.example/bjwshd.m3u8\n", seen, candidates)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0][1], "https://one.example/bjwshd.m3u8")

    def test_blocklist_matches_exact_channel_and_route_pair_only(self):
        blocked_url = "http://69.30.245.50/live/cctv6.m3u8"
        self.assertTrue(check.is_blocked_route(("#EXTINF:-1,CCTV-6", blocked_url)))
        self.assertFalse(check.is_blocked_route(("#EXTINF:-1,CCTV-8", blocked_url)))
        self.assertFalse(check.is_blocked_route(("#EXTINF:-1,CCTV-6", "http://clean.example/cctv6.m3u8")))


if __name__ == "__main__":
    unittest.main()
