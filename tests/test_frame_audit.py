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


    def test_blocklist_matches_exact_channel_and_route_pair_only(self):
        blocked_url = "http://69.30.245.50/live/cctv6.m3u8"
        self.assertTrue(check.is_blocked_route(("#EXTINF:-1,CCTV-6", blocked_url)))
        self.assertEqual(check.blocked_route_reason(("#EXTINF:-1,CCTV-6", blocked_url)), "persistent_hardcoded_ad_overlay")
        self.assertEqual(
            check.blocked_route_reason(("#EXTINF:-1,天津体育", "http://63.141.230.178:82/gslb/zbdq5.m3u8?id=tjtv5")),
            "wrong_channel_or_card_game_content",
        )
        self.assertFalse(check.is_blocked_route(("#EXTINF:-1,CCTV-8", blocked_url)))
        self.assertFalse(check.is_blocked_route(("#EXTINF:-1,CCTV-6", "http://clean.example/cctv6.m3u8")))
        self.assertTrue(check.is_blocked_route(("#EXTINF:-1,CCTV-14", "http://38.75.136.137:98/gslb/dsdqbv/cctv14hd.m3u8?auth=test20251009")))
        self.assertTrue(check.is_blocked_route(("#EXTINF:-1,CCTV-3", "http://69.30.245.50/live/cctv3.m3u8")))
        self.assertTrue(check.is_blocked_route(("#EXTINF:-1,CCTV-15", "http://198.204.228.26/live/cctv15hd.m3u8")))
        self.assertTrue(check.is_blocked_route(("#EXTINF:-1,山西卫视", "http://204.12.221.218:8181/3m1080p/sxws.m3u8")))
        self.assertEqual(
            check.blocked_route_reason(("#EXTINF:-1,湖南卫视", "http://hlsal-ldvt.qing.mgtv.com/nn_live/nn_x64/dWlwPTEyNy4wLjAuMSZ1aWQ9cWluZy1jbXMmbm5fdGltZXpvbmU9OCZjZG5leF9pZD1hbF9obHNfbGR2dCZ1dWlkPTliODY4NmU5ZTM2YzYwMmMmZT02OTE0NjA0JnY9MSZpZD1ITldTWkdTVCZzPTcwN2RiYTc2YzJjNmJmMTQ4MmUyZGYzOWU2NWM3YWFi/HNWSZGST.m3u8")),
            "dynamic_or_expiring_token",
        )


if __name__ == "__main__":
    unittest.main()
