"""The few Telegram Bot API calls the bot needs."""
import json
import urllib.error
import urllib.request
import uuid
from pathlib import Path


class Telegram:
    def __init__(self, token, chat_id, opener=urllib.request.urlopen):
        self.base, self.chat_id, self.opener = f"https://api.telegram.org/bot{token}/", str(chat_id), opener

    def call(self, method, **params):
        req = urllib.request.Request(self.base + method, data=json.dumps(params).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with self.opener(req, timeout=60) as reply:
                data = json.loads(reply.read())
        except urllib.error.HTTPError as e:
            data = json.loads(e.read() or b"{}")
        if not data.get("ok"):
            raise RuntimeError(f"Telegram {method}: {data.get('description')}")
        return data["result"]

    def get_updates(self, offset):
        return self.call("getUpdates", offset=offset, timeout=0, allowed_updates=["message", "callback_query"])

    def _upload(self, method, fields, files):
        """multipart/form-data POST: fields are plain values, files are {name: path}."""
        boundary = uuid.uuid4().hex
        parts = []
        for name, value in fields.items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
        for name, path in files.items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{Path(path).name}"\r\n'
                         f"Content-Type: {'video/mp4' if Path(path).suffix == '.mp4' else 'image/jpeg'}\r\n\r\n".encode() + Path(path).read_bytes() + b"\r\n")
        body = b"".join(parts) + f"--{boundary}--\r\n".encode()
        req = urllib.request.Request(self.base + method, data=body, method="POST",
                                     headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        try:
            with self.opener(req, timeout=120) as reply:
                data = json.loads(reply.read())
        except urllib.error.HTTPError as e:
            data = json.loads(e.read() or b"{}")
        if not data.get("ok"):
            raise RuntimeError(f"Telegram {method}: {data.get('description')}")
        return data["result"]

    def send_album(self, paths):
        """Uploads the picture files themselves (Telegram cannot always fetch them from a link)."""
        paths = list(paths)[:10]
        if len(paths) == 1:
            kind = "video" if Path(paths[0]).suffix == ".mp4" else "photo"
            self._upload(f"send{kind.title()}", {"chat_id": self.chat_id}, {kind: paths[0]})
        else:
            media = [{"type": "video" if Path(p).suffix == ".mp4" else "photo", "media": f"attach://p{i}"}
                     for i, p in enumerate(paths)]
            self._upload("sendMediaGroup", {"chat_id": self.chat_id, "media": json.dumps(media)},
                         {f"p{i}": p for i, p in enumerate(paths)})

    def send_text(self, text, buttons=None):
        params = {"chat_id": self.chat_id, "text": text, "disable_web_page_preview": True}
        if buttons:
            rows = buttons if isinstance(buttons[0], list) else [buttons]  # one row, or a list of rows
            params["reply_markup"] = {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in rows]}
        return self.call("sendMessage", **params).get("message_id")

    def remove_buttons(self, message_id):
        self.call("editMessageReplyMarkup", chat_id=self.chat_id, message_id=message_id,
                  reply_markup={"inline_keyboard": []})

    def answer_callback(self, callback_id, text):
        self.call("answerCallbackQuery", callback_query_id=callback_id, text=text)
