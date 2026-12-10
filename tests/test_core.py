import unittest
from datetime import datetime, timedelta, timezone

from bot import core

TZ = timezone(timedelta(hours=4))
CFG = {"utc_offset": 4, "preview": "14:00", "feed_time": "21:00", "story_time": "07:00",
       "story_days": ["Sun", "Tue", "Thu"], "window_hours": 3, "chat_id": "111"}
MANIFEST = {
    "feed": [{"id": "feed-001", "title": "أ", "pics": ["posts/feed/001/1.jpg"], "caption": "نص ١", "caption_h": "نص ١ب"},
             {"id": "feed-002", "title": "ب", "pics": ["posts/feed/002/1.jpg", "posts/feed/002/2.jpg"], "caption": "نص ٢"},
             {"id": "feed-003", "title": "ج", "pics": ["posts/feed/003/1.jpg"], "caption": "x" * 2201}],
    "stories": [{"id": "story-01", "title": "س", "pics": ["posts/stories/01/1.jpg", "posts/stories/01/2.jpg"]}],
}


def at(day, hour, minute=0):  # December 2026; 14 Dec 2026 is a Monday
    return datetime(2026, 12, day, hour, minute, tzinfo=TZ)


def tap(data, chat=111, uid=1):
    return {"update_id": uid, "callback_query": {"id": f"cb{uid}", "data": data, "message": {"chat": {"id": chat}}}}


def text(t, chat=111, uid=1, reply_to=None):
    msg = {"chat": {"id": chat}, "text": t}
    if reply_to:
        msg["reply_to_message"] = {"text": reply_to}
    return {"update_id": uid, "message": msg}


def run(state, now, updates=(), manifest=MANIFEST):
    return core.tick(state, now, list(updates), manifest, CFG)


def kinds(actions, kind):
    return [a for a in actions if a.kind == kind]


class Core(unittest.TestCase):
    def preview_monday(self):
        state, actions = run(core.new_state(), at(14, 14, 5))
        return state, actions

    def test_preview_sent_once_at_1400(self):
        state, actions = run(core.new_state(), at(14, 13, 50))
        self.assertEqual(kinds(actions, "send_preview"), [])
        state, actions = run(state, at(14, 14, 5))
        feed = [a for a in kinds(actions, "send_preview") if a.slot == "2026-12-14 feed"]
        self.assertEqual(len(feed), 1)
        self.assertEqual(feed[0].payload["item"]["id"], "feed-001")
        state, actions = run(state, at(14, 14, 20))
        self.assertEqual(kinds(actions, "send_preview"), [])

    def test_preview_includes_story_when_tomorrow_is_story_day(self):
        state, actions = self.preview_monday()
        slots = {a.slot for a in kinds(actions, "send_preview")}
        self.assertIn("2026-12-15 story", slots)  # Tuesday morning
        state, actions = run(core.new_state(), at(15, 14, 5))  # Tuesday -> Wednesday: no story
        self.assertEqual({a.slot for a in kinds(actions, "send_preview")}, {"2026-12-15 feed"})

    def test_no_publish_without_approval(self):
        state, _ = self.preview_monday()
        state, actions = run(state, at(14, 21, 5))
        self.assertEqual(kinds(actions, "publish"), [])

    def test_approved_publishes_at_2100(self):
        state, _ = self.preview_monday()
        state, _ = run(state, at(14, 15), [tap("ok|2026-12-14 feed")])
        state, actions = run(state, at(14, 20, 50))
        self.assertEqual(kinds(actions, "publish"), [])
        state, actions = run(state, at(14, 21, 5))
        pub = kinds(actions, "publish")
        self.assertEqual(len(pub), 1)
        self.assertEqual(pub[0].payload["caption"], "نص ١")
        self.assertEqual(pub[0].payload["item"]["pics"], ["posts/feed/001/1.jpg"])

    def test_posted_slot_never_posts_again(self):
        state, _ = self.preview_monday()
        state, _ = run(state, at(14, 15), [tap("ok|2026-12-14 feed")])
        state, actions = run(state, at(14, 21, 5))
        state, _ = core.apply_publish_result(state, "2026-12-14 feed", True, "https://instagram.com/p/x")
        self.assertEqual(state["next_feed"], 1)
        state, actions = run(state, at(14, 21, 20), [tap("ok|2026-12-14 feed", uid=2)])
        self.assertEqual(kinds(actions, "publish"), [])
        self.assertEqual(state["slots"]["2026-12-14 feed"]["status"], "posted")

    def test_late_approval_within_window_posts(self):
        state, _ = self.preview_monday()
        state, actions = run(state, at(14, 21, 5))
        self.assertTrue(kinds(actions, "send_text"))  # reminder that it is time and not approved
        state, actions = run(state, at(14, 21, 40), [tap("ok|2026-12-14 feed")])
        self.assertEqual(len(kinds(actions, "publish")), 1)

    def test_approval_after_window_is_missed(self):
        state, _ = self.preview_monday()
        state, actions = run(state, at(15, 0, 5))
        self.assertEqual(state["slots"]["2026-12-14 feed"]["status"], "missed")
        state, actions = run(state, at(15, 0, 10), [tap("ok|2026-12-14 feed")])
        self.assertEqual(kinds(actions, "publish"), [])
        self.assertEqual(state["next_feed"], 0)
        state, actions = run(state, at(15, 14, 5))
        feed = [a for a in kinds(actions, "send_preview") if a.slot == "2026-12-15 feed"]
        self.assertEqual(feed[0].payload["item"]["id"], "feed-001")

    def test_skip_keeps_item_for_tomorrow(self):
        state, _ = self.preview_monday()
        state, _ = run(state, at(14, 15), [tap("skip|2026-12-14 feed")])
        state, actions = run(state, at(14, 21, 5))
        self.assertEqual(kinds(actions, "publish"), [])
        state, actions = run(state, at(15, 14, 5))
        feed = [a for a in kinds(actions, "send_preview") if a.slot == "2026-12-15 feed"]
        self.assertEqual(feed[0].payload["item"]["id"], "feed-001")

    def test_edit_flow_replaces_caption_and_repreviews(self):
        state, _ = self.preview_monday()
        state, actions = run(state, at(14, 15), [tap("edit|2026-12-14 feed")])
        self.assertIn("أرسل", kinds(actions, "answer_callback")[0].payload["text"])
        state, actions = run(state, at(14, 15, 15), [text("نص معدّل", uid=2)])
        again = kinds(actions, "send_preview")
        self.assertEqual(len(again), 1)
        self.assertEqual(again[0].payload["caption"], "نص معدّل")
        state, _ = run(state, at(14, 15, 30), [tap("ok|2026-12-14 feed", uid=3)])
        state, actions = run(state, at(14, 21, 5))
        self.assertEqual(kinds(actions, "publish")[0].payload["caption"], "نص معدّل")

    def test_reply_to_preview_replaces_caption_without_tapping(self):
        state, _ = self.preview_monday()
        state, actions = run(state, at(14, 15), [text("نصي", reply_to="📅 منشور ... (2026-12-14 feed)")])
        self.assertEqual(kinds(actions, "send_preview")[0].payload["caption"], "نصي")
        self.assertEqual(state["slots"]["2026-12-14 feed"]["caption"], "نصي")

    def test_preview_carries_both_versions(self):
        _, actions = self.preview_monday()
        p = [a for a in kinds(actions, "send_preview") if a.slot == "2026-12-14 feed"][0].payload
        self.assertEqual((p["caption"], p["caption_h"]), ("نص ١", "نص ١ب"))

    def test_choosing_second_version_publishes_it(self):
        state, _ = self.preview_monday()
        state, _ = run(state, at(14, 15), [tap("ok2|2026-12-14 feed")])
        state, actions = run(state, at(14, 21, 5))
        self.assertEqual(kinds(actions, "publish")[0].payload["caption"], "نص ١ب")

    def test_choosing_first_version_publishes_it(self):
        state, _ = self.preview_monday()
        state, _ = run(state, at(14, 15), [tap("ok1|2026-12-14 feed")])
        state, actions = run(state, at(14, 21, 5))
        self.assertEqual(kinds(actions, "publish")[0].payload["caption"], "نص ١")

    def test_changed_item_while_waiting_is_previewed_again(self):
        state, _ = self.preview_monday()
        changed = {**MANIFEST, "feed": [{**MANIFEST["feed"][0], "version": "new"}] + MANIFEST["feed"][1:]}
        state, actions = run(state, at(14, 16), manifest=changed)
        self.assertEqual(len(kinds(actions, "send_preview")), 1)
        state, actions = run(state, at(14, 16, 15), manifest=changed)
        self.assertEqual(kinds(actions, "send_preview"), [])

    def test_edit_after_approval_needs_new_approval(self):
        state, _ = self.preview_monday()
        state, _ = run(state, at(14, 15), [tap("ok|2026-12-14 feed")])
        state, _ = run(state, at(14, 15, 5), [tap("edit|2026-12-14 feed", uid=2)])
        state, _ = run(state, at(14, 15, 10), [text("جديد", uid=3)])
        state, actions = run(state, at(14, 21, 5))
        self.assertEqual(kinds(actions, "publish"), [])

    def test_text_without_edit_request_ignored(self):
        state, _ = self.preview_monday()
        state, actions = run(state, at(14, 15), [text("مرحبا")])
        self.assertEqual(kinds(actions, "send_preview"), [])
        self.assertIsNone(state["slots"]["2026-12-14 feed"]["caption"])

    def test_other_chat_ignored(self):
        state, _ = self.preview_monday()
        state, actions = run(state, at(14, 15), [tap("ok|2026-12-14 feed", chat=999)])
        self.assertEqual(state["slots"]["2026-12-14 feed"]["status"], "previewed")
        self.assertEqual(actions, [])
        self.assertEqual(state["tg_offset"], 2)  # still marked as read

    def test_long_caption_cannot_be_approved(self):
        state = core.new_state()
        state["next_feed"] = 2
        state, actions = run(state, at(14, 14, 5))
        prev = [a for a in kinds(actions, "send_preview") if a.slot == "2026-12-14 feed"][0]
        self.assertFalse(prev.payload["can_approve"])
        state, actions = run(state, at(14, 15), [tap("ok|2026-12-14 feed")])
        self.assertEqual(state["slots"]["2026-12-14 feed"]["status"], "previewed")
        self.assertEqual(len(kinds(actions, "answer_callback")), 1)

    def test_pause_blocks_preview_and_publish(self):
        state, _ = run(core.new_state(), at(14, 13), [text("/pause")])
        state, actions = run(state, at(14, 14, 5))
        self.assertEqual(kinds(actions, "send_preview"), [])
        state, actions = run(state, at(14, 14, 10), [text("/resume", uid=2)])
        self.assertTrue(kinds(actions, "send_preview"))
        state, _ = run(state, at(14, 15), [tap("ok|2026-12-14 feed", uid=3)])
        state, _ = run(state, at(14, 16), [text("/pause", uid=4)])
        state, actions = run(state, at(14, 21, 5))
        self.assertEqual(kinds(actions, "publish"), [])

    def test_publish_error_keeps_slot_and_notifies(self):
        state, _ = self.preview_monday()
        state, _ = run(state, at(14, 15), [tap("ok|2026-12-14 feed")])
        state, _ = run(state, at(14, 21, 5))
        state, actions = core.apply_publish_result(state, "2026-12-14 feed", False, "token expired")
        self.assertEqual(state["slots"]["2026-12-14 feed"]["status"], "approved")
        self.assertEqual(state["next_feed"], 0)
        self.assertIn("token expired", kinds(actions, "send_text")[0].payload["text"])
        state, actions = run(state, at(14, 21, 20))
        self.assertEqual(len(kinds(actions, "publish")), 1)  # retried

    def test_story_resumes_after_partial_publish(self):
        state, _ = self.preview_monday()
        state, _ = run(state, at(14, 15), [tap("ok|2026-12-15 story")])
        state, actions = run(state, at(15, 7, 5))
        self.assertEqual(kinds(actions, "publish")[0].payload["start_frame"], 0)
        state, _ = core.apply_publish_result(state, "2026-12-15 story", False, "timeout", frames_done=1)
        state, actions = run(state, at(15, 7, 20))
        self.assertEqual(kinds(actions, "publish")[0].payload["start_frame"], 1)
        state, actions = core.apply_publish_result(state, "2026-12-15 story", True, "", frames_done=2)
        self.assertEqual(state["next_story"], 1)
        self.assertIn("Highlight", kinds(actions, "send_text")[0].payload["text"])

    def test_end_of_list_stops_quietly(self):
        state = core.new_state()
        state["next_feed"], state["next_story"] = 3, 1
        state, actions = run(state, at(14, 14, 5))
        self.assertEqual(kinds(actions, "send_preview"), [])
        self.assertEqual(len(kinds(actions, "send_text")), 1)  # told once
        state, actions = run(state, at(15, 14, 5))
        self.assertEqual(kinds(actions, "send_text"), [])

    def approved_and_due(self):
        state, _ = self.preview_monday()
        state, _ = run(state, at(14, 15), [tap("ok|2026-12-14 feed")])
        return state

    def test_publishing_leftover_becomes_uncertain_and_asks(self):
        state = self.approved_and_due()
        state["slots"]["2026-12-14 feed"]["status"] = "publishing"  # a run died mid-publish
        state, actions = run(state, at(14, 21, 20))
        self.assertEqual(kinds(actions, "publish"), [])
        self.assertEqual(state["slots"]["2026-12-14 feed"]["status"], "uncertain")
        asks = [a for a in kinds(actions, "send_text") if a.payload.get("buttons")]
        self.assertEqual(len(asks), 1)

    def test_uncertain_never_republishes_or_expires(self):
        state = self.approved_and_due()
        state, _ = core.apply_publish_result(state, "2026-12-14 feed", False, "timeout", uncertain=True)
        self.assertEqual(state["slots"]["2026-12-14 feed"]["status"], "uncertain")
        for hour in (21, 22, 23):
            state, actions = run(state, at(14, hour, 30))
            self.assertEqual(kinds(actions, "publish"), [])
        state, _ = run(state, at(15, 1))
        self.assertEqual(state["slots"]["2026-12-14 feed"]["status"], "uncertain")

    def test_uncertain_done_button_marks_posted(self):
        state = self.approved_and_due()
        state, _ = core.apply_publish_result(state, "2026-12-14 feed", False, "timeout", uncertain=True)
        state, _ = run(state, at(14, 22), [tap("done|2026-12-14 feed", uid=5)])
        self.assertEqual(state["slots"]["2026-12-14 feed"]["status"], "posted")
        self.assertEqual(state["next_feed"], 1)

    def test_uncertain_retry_button_reapproves(self):
        state = self.approved_and_due()
        state, _ = core.apply_publish_result(state, "2026-12-14 feed", False, "timeout", uncertain=True)
        state, actions = run(state, at(14, 22), [tap("retry|2026-12-14 feed", uid=5)])
        self.assertEqual(len(kinds(actions, "publish")), 1)

    def test_changed_item_after_approval_needs_new_approval(self):
        state = self.approved_and_due()
        changed = {"feed": [dict(MANIFEST["feed"][0], version="new")] + MANIFEST["feed"][1:], "stories": MANIFEST["stories"]}
        state, actions = run(state, at(14, 21, 5), manifest=changed)
        self.assertEqual(kinds(actions, "publish"), [])
        self.assertEqual(state["slots"]["2026-12-14 feed"]["status"], "previewed")
        self.assertEqual(len(kinds(actions, "send_preview")), 1)

    def test_dry_run_does_not_advance(self):
        state = self.approved_and_due()
        state, _ = core.apply_publish_result(state, "2026-12-14 feed", True, "(تجربة)", dry=True)
        self.assertEqual(state["next_feed"], 0)
        self.assertEqual(state["slots"]["2026-12-14 feed"]["status"], "posted")

    def test_tap_answer_clears_buttons_and_confirms(self):
        state, _ = self.preview_monday()
        upd = tap("ok|2026-12-14 feed")
        upd["callback_query"]["message"]["message_id"] = 42
        state, actions = run(state, at(14, 15), [upd])
        ans = kinds(actions, "answer_callback")[0].payload
        self.assertEqual(ans["message_id"], 42)
        self.assertTrue(ans["clear"])

    def test_partial_story_carries_frames_to_next_slot(self):
        state, _ = self.preview_monday()
        state, _ = run(state, at(14, 15), [tap("ok|2026-12-15 story")])
        state, _ = run(state, at(15, 7, 5))
        state, _ = core.apply_publish_result(state, "2026-12-15 story", False, "x", frames_done=1)
        state, _ = run(state, at(15, 10, 5))  # missed
        state, _ = run(state, at(16, 14, 5))  # Wednesday preview -> Thursday story
        self.assertEqual(state["slots"]["2026-12-17 story"]["frames_done"], 1)

    def test_status_command_replies(self):
        state, actions = run(core.new_state(), at(14, 10), [text("/status")])
        self.assertEqual(len(kinds(actions, "send_text")), 1)


class ManualDay(unittest.TestCase):
    CFG = {**CFG, "manual": True, "post_times": ["19:00", "21:00", "23:00"]}

    def tick(self, state, now):
        return core.tick(state, now, [], MANIFEST, self.CFG)

    def test_whole_day_sent_at_preview_time(self):
        state, actions = self.tick(core.new_state(), at(14, 13, 50))
        self.assertEqual(kinds(actions, "hand_over"), [])
        state, actions = self.tick(state, at(14, 14, 5))
        sent = kinds(actions, "hand_over")
        self.assertEqual([a.payload["item"]["id"] for a in sent], ["feed-001", "feed-002", "feed-003"])
        self.assertEqual([a.payload["time"] for a in sent], ["19:00", "21:00", "23:00"])
        self.assertEqual(sent[0].payload["caption_h"], "نص ١ب")
        self.assertEqual(state["next_feed"], 3)
        self.assertEqual(sorted(k for k in state["slots"] if "feed" in k), ["2026-12-14 feed", "2026-12-14 feed 2", "2026-12-14 feed 3"])
        state, actions = self.tick(state, at(14, 23, 30))  # nothing more that day, no reminders
        self.assertEqual([a for a in actions if a.kind != "send_preview"], [])

    def test_list_runs_out(self):
        state, _ = self.tick(core.new_state(), at(14, 14, 5))
        state, actions = self.tick(state, at(15, 14, 5))
        self.assertEqual(kinds(actions, "hand_over"), [])
        self.assertTrue(any("انتهت" in a.payload["text"] for a in kinds(actions, "send_text")))


if __name__ == "__main__":
    unittest.main()
