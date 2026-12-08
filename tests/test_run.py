import unittest

from bot import run


class Boom:
    def get_updates(self, offset):
        raise RuntimeError("telegram down")


class RunTests(unittest.TestCase):
    def test_telegram_outage_gives_no_updates(self):
        self.assertEqual(run.fetch_updates(Boom(), 5), [])

    def test_picture_links_carry_version(self):
        cfg = {"repo": "me/himma-posts", "branch": "main"}
        item = {"pics": ["posts/feed/001/1.jpg", "posts/feed/001/2.jpg"], "version": "abcdef1234567890"}
        self.assertEqual(run.picture_urls(cfg, item, 1),
                         ["https://raw.githubusercontent.com/me/himma-posts/main/posts/feed/001/2.jpg?v=abcdef1234"])

    def test_publishing_is_only_attempted_after_state_is_pushed(self):
        calls = []

        class IG:
            def publish_feed(self, urls, caption):
                calls.append("publish")
                return "L"

        state = {"next_feed": 0, "next_story": 0, "slots": {"2026-12-14 feed": {
            "item": "feed-001", "status": "approved", "caption": None, "frames_done": 0}}}
        action = run.core.Action("publish", "2026-12-14 feed", {
            "kind": "feed", "item": {"id": "feed-001", "title": "t", "pics": ["a.jpg"]}, "caption": "c", "start_frame": 0})
        cfg = {"repo": "r", "branch": "main"}
        new, _ = run.publish(IG(), None, cfg, action, state, dry=False, push=lambda: False, save=lambda s: None)
        self.assertEqual(calls, [])
        self.assertEqual(new["slots"]["2026-12-14 feed"]["status"], "approved")
        new, _ = run.publish(IG(), None, cfg, action, state, dry=False, push=lambda: True, save=lambda s: None)
        self.assertEqual(calls, ["publish"])
        self.assertEqual(new["slots"]["2026-12-14 feed"]["status"], "posted")

    def test_preview_shows_both_versions_with_a_choice(self):
        sent = []

        class TG:
            def send_album(self, paths):
                sent.append(("album", len(paths)))

            def send_text(self, text, buttons=None):
                sent.append((text, buttons))

        action = run.core.Action("send_preview", "2026-12-14 feed", {
            "kind": "feed", "item": {"id": "feed-001", "title": "t", "pics": ["a.jpg"]}, "caption": "أولى",
            "caption_h": "ثانية", "caption_only": False, "can_approve": True, "when": "2026-12-14 21:00"})
        run.preview(TG(), {}, action)
        self.assertEqual(sent[0], ("album", 1))
        self.assertIn("أولى", sent[1][0])
        self.assertIn("(2026-12-14 feed)", sent[1][0])
        self.assertIn("ثانية", sent[2][0])
        self.assertEqual([d for row in sent[2][1] for _, d in row],
                         ["ok1|2026-12-14 feed", "ok2|2026-12-14 feed", "edit|2026-12-14 feed", "skip|2026-12-14 feed"])


if __name__ == "__main__":
    unittest.main()
