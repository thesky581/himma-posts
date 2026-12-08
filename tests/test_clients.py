import io
import json
import unittest
import urllib.parse

from bot.instagram import Instagram
from bot.telegram import Telegram


class FakeOpener:
    """Records requests; answers from a list of (substring-of-url, reply dict)."""
    def __init__(self, replies):
        self.replies, self.calls = replies, []

    def __call__(self, req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else req
        body = req.data.decode() if getattr(req, "data", None) else ""
        params = dict(urllib.parse.parse_qsl(body)) if body and not body.startswith("{") else (json.loads(body) if body else {})
        self.calls.append((req.get_method() if hasattr(req, "get_method") else "GET", url, params))
        for key, reply in self.replies:
            if key in url:
                return io.BytesIO(json.dumps(reply).encode())
        raise AssertionError("unexpected " + url)


def ig(replies):
    opener = FakeOpener(replies)
    return Instagram("TOKEN", "IGID", opener=opener, sleep=lambda s: None), opener


class InstagramTests(unittest.TestCase):
    def test_single_picture_feed(self):
        client, op = ig([("/IGID/media_publish", {"id": "M1"}), ("/IGID/media", {"id": "C1"}),
                         ("/C1?", {"status_code": "FINISHED"}), ("/M1?", {"permalink": "https://instagram.com/p/a"})])
        link = client.publish_feed(["https://x/1.jpg"], "نص")
        self.assertEqual(link, "https://instagram.com/p/a")
        create = op.calls[0][2]
        self.assertEqual(create["image_url"], "https://x/1.jpg")
        self.assertEqual(create["caption"], "نص")
        self.assertNotIn("children", create)
        self.assertEqual([c[2].get("creation_id") for c in op.calls if "media_publish" in c[1]], ["C1"])

    def test_carousel_order_and_parameters(self):
        ids = iter(["K1", "K2", "CAR"])
        client, op = ig([("/IGID/media_publish", {"id": "M2"}), ("/M2?", {"permalink": "L"}),
                         ("?fields=status_code", {"status_code": "FINISHED"})])
        orig = op.__call__

        def call(req, timeout=None):
            if req.full_url.endswith("/IGID/media"):
                op.calls.append(("POST", req.full_url, dict(urllib.parse.parse_qsl(req.data.decode()))))
                return io.BytesIO(json.dumps({"id": next(ids)}).encode())
            return orig(req, timeout)
        client.opener = call
        client.publish_feed(["https://x/1.jpg", "https://x/2.jpg"], "نص")
        creates = [c[2] for c in op.calls if c[1].endswith("/IGID/media")]
        self.assertEqual([c.get("image_url") for c in creates[:2]], ["https://x/1.jpg", "https://x/2.jpg"])
        self.assertTrue(all(c["is_carousel_item"] == "true" for c in creates[:2]))
        self.assertEqual(creates[2]["media_type"], "CAROUSEL")
        self.assertEqual(creates[2]["children"], "K1,K2")
        self.assertEqual(creates[2]["caption"], "نص")

    def test_story(self):
        client, op = ig([("/IGID/media_publish", {"id": "S1"}), ("/IGID/media", {"id": "C9"}),
                         ("/C9?", {"status_code": "FINISHED"})])
        client.publish_story("https://x/s.jpg")
        self.assertEqual(op.calls[0][2]["media_type"], "STORIES")
        self.assertEqual(op.calls[0][2]["image_url"], "https://x/s.jpg")

    def test_permalink_failure_still_counts_as_published(self):
        client, _ = ig([("/IGID/media_publish", {"id": "M1"}), ("/IGID/media", {"id": "C1"}),
                        ("/C1?", {"status_code": "FINISHED"}), ("/M1?", {"error": {"message": "boom"}})])
        self.assertEqual(client.publish_feed(["https://x/1.jpg"], "نص"), "")

    def test_media_publish_error_is_uncertain(self):
        from bot.instagram import PublishUncertain
        client, _ = ig([("/IGID/media_publish", {"error": {"message": "timeout"}}), ("/IGID/media", {"id": "C1"}),
                        ("/C1?", {"status_code": "FINISHED"})])
        with self.assertRaises(PublishUncertain):
            client.publish_feed(["https://x/1.jpg"], "نص")

    def test_container_error_raises(self):
        client, _ = ig([("/IGID/media", {"id": "C1"}), ("/C1?", {"status_code": "ERROR", "status": "bad image"})])
        with self.assertRaises(RuntimeError):
            client.publish_feed(["https://x/1.jpg"], "نص")


class TelegramTests(unittest.TestCase):
    def test_buttons_serialise_to_inline_keyboard(self):
        op = FakeOpener([("sendMessage", {"ok": True, "result": {"message_id": 7}})])
        tg = Telegram("T", "111", opener=op)
        mid = tg.send_text("مرحبا", buttons=[("✅ انشر", "ok|k"), ("⏭ أجّل", "skip|k")])
        self.assertEqual(mid, 7)
        sent = op.calls[0][2]
        self.assertEqual(sent["chat_id"], "111")
        self.assertEqual(sent["reply_markup"]["inline_keyboard"],
                         [[{"text": "✅ انشر", "callback_data": "ok|k"}, {"text": "⏭ أجّل", "callback_data": "skip|k"}]])

    def test_album_uploads_the_files_themselves(self):
        import tempfile
        from pathlib import Path
        sent = []

        def opener(req, timeout=None):
            sent.append((req.full_url, req.get_header("Content-type"), req.data))
            return io.BytesIO(b'{"ok": true, "result": []}')
        with tempfile.TemporaryDirectory() as d:
            paths = []
            for i in (1, 2):
                p = Path(d) / f"{i}.jpg"
                p.write_bytes(b"JPEGDATA%d" % i)
                paths.append(p)
            tg = Telegram("T", "111", opener=opener)
            tg.send_album(paths)
            tg.send_album(paths[:1])
        url, ctype, body = sent[0]
        self.assertIn("sendMediaGroup", url)
        self.assertTrue(ctype.startswith("multipart/form-data"))
        self.assertIn(b"attach://p0", body)
        self.assertIn(b"JPEGDATA1", body)
        self.assertIn(b"JPEGDATA2", body)
        self.assertIn("sendPhoto", sent[1][0])
        self.assertIn(b"JPEGDATA1", sent[1][2])

    def test_error_reply_raises(self):
        op = FakeOpener([("sendMessage", {"ok": False, "description": "chat not found"})])
        with self.assertRaises(RuntimeError):
            Telegram("T", "111", opener=op).send_text("x")


if __name__ == "__main__":
    unittest.main()
