"""Mock RSS site for plan section 11.1 (channel B): 20 items, then 0 new, then +1.

GET  /feed.xml           RSS 2.0 with the current items
GET  /article/<salt>/<n> article page (HTML) the collector fetches for each item
POST /reset              fresh salt + 20 items (returns {"salt", "count"}) so every test run uses never-seen content
POST /add                append one item (returns {"salt", "count"})
"""

from __future__ import annotations

import json
import os
import uuid
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from xml.sax.saxutils import escape

BASE = os.environ.get("MOCK_BASE", "http://mock-rss:8000")
INITIAL_ITEMS = 20

STATE = {"salt": uuid.uuid4().hex[:8], "count": INITIAL_ITEMS}


def _title(salt: str, n: int) -> str:
    return f"ข่าวทดสอบ {salt} ลำดับ {n}: แนวปฏิบัติ AI และ PDPA ของหน่วยงานรัฐ"


def _article_html(salt: str, n: int) -> str:
    body = (
        f"หน่วยงานรัฐประกาศแนวปฏิบัติการใช้ปัญญาประดิษฐ์ (AI) ที่เกี่ยวข้องกับข้อมูลส่วนบุคคล PDPA "
        f"และความมั่นคงปลอดภัยไซเบอร์ รหัสข่าวทดสอบ {salt}-{n} ใช้ตรวจการดึงอัตโนมัติของช่องทาง B"
    )
    return f"<html><head><title>{escape(_title(salt, n))}</title></head><body><article><p>{escape(body)}</p></article></body></html>"


def _feed() -> str:
    salt, count = STATE["salt"], STATE["count"]
    items = "".join(
        f"<item><title>{escape(_title(salt, n))}</title><link>{BASE}/article/{salt}/{n}</link>"
        f"<guid>{BASE}/article/{salt}/{n}</guid><pubDate>{formatdate(usegmt=True)}</pubDate></item>"
        for n in range(count, 0, -1)  # newest first, like a real feed
    )
    return f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>N2B mock feed</title><link>{BASE}</link><description>mock</description>{items}</channel></rss>'


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: str, ctype: str = "application/json") -> None:
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        if self.path == "/health":
            self._send(200, json.dumps({"ok": True}))
        elif self.path.startswith("/feed.xml"):
            self._send(200, _feed(), "application/rss+xml")
        elif self.path.startswith("/article/"):
            try:
                _, _, salt, n = self.path.split("/")[:4]
                self._send(200, _article_html(salt, int(n)), "text/html")
            except ValueError:
                self._send(404, "{}")
        else:
            self._send(404, "{}")

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        if self.path == "/reset":
            STATE.update(salt=uuid.uuid4().hex[:8], count=INITIAL_ITEMS)
        elif self.path == "/add":
            STATE["count"] += 1
        else:
            self._send(404, "{}")
            return
        self._send(200, json.dumps(STATE))

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - signature fixed by http.server
        return


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()  # noqa: S104 - container-internal test server
