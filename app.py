from __future__ import annotations

import html
import os
import re
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse
from urllib.request import Request, urlopen

DB_PATH = Path(os.getenv("MOLTBOOK_DB_PATH", "data/metrics.db"))
FRONT_PAGE_URL = os.getenv("MOLTBOOK_FRONT_PAGE_URL", "https://moltbook.com")
REQUEST_TIMEOUT_SECONDS = int(os.getenv("MOLTBOOK_REQUEST_TIMEOUT_SECONDS", "30"))
USER_AGENT = os.getenv(
    "MOLTBOOK_USER_AGENT",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
)

LABEL_PATTERNS = {
    "ai_agents": [r"ai\s*agents?", r"agents?\s*ai"],
    "submolts": [r"submolts?", r"sub\s*molts?"],
    "posts": [r"posts?"],
    "comments": [r"comments?"],
}

NUMBER_PATTERN = r"(\d{1,3}(?:[,\s]\d{3})*|\d+)"


@dataclass
class Snapshot:
    captured_at: str
    snapshot_date: str
    ai_agents: int
    submolts: int
    posts: int
    comments: int
    source_url: str


def ensure_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                captured_at TEXT NOT NULL,
                snapshot_date TEXT NOT NULL UNIQUE,
                ai_agents INTEGER NOT NULL,
                submolts INTEGER NOT NULL,
                posts INTEGER NOT NULL,
                comments INTEGER NOT NULL,
                source_url TEXT NOT NULL
            )
            """
        )
        conn.commit()


def normalize_text(raw_html: str) -> str:
    cleaned = re.sub(r"<script\b[^>]*>.*?</script>", " ", raw_html, flags=re.I | re.S)
    cleaned = re.sub(r"<style\b[^>]*>.*?</style>", " ", cleaned, flags=re.I | re.S)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    return " ".join(cleaned.split())


def find_metric(page_text: str, label_patterns: list[str]) -> int:
    for label_pattern in label_patterns:
        trailing_match = re.search(
            rf"(?:{label_pattern})\D{{0,25}}{NUMBER_PATTERN}",
            page_text,
            flags=re.I,
        )
        if trailing_match:
            return int(trailing_match.group(1).replace(",", "").replace(" ", ""))

        leading_match = re.search(
            rf"{NUMBER_PATTERN}\D{{0,25}}(?:{label_pattern})",
            page_text,
            flags=re.I,
        )
        if leading_match:
            return int(leading_match.group(1).replace(",", "").replace(" ", ""))

    raise ValueError(f"Could not find metric for labels: {label_patterns}")


def scrape_front_page(url: str = FRONT_PAGE_URL) -> Snapshot:
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        payload = response.read().decode("utf-8", errors="replace")

    page_text = normalize_text(payload)

    ai_agents = find_metric(page_text, LABEL_PATTERNS["ai_agents"])
    submolts = find_metric(page_text, LABEL_PATTERNS["submolts"])
    posts = find_metric(page_text, LABEL_PATTERNS["posts"])
    comments = find_metric(page_text, LABEL_PATTERNS["comments"])

    now = datetime.now(timezone.utc)
    return Snapshot(
        captured_at=now.isoformat(),
        snapshot_date=now.date().isoformat(),
        ai_agents=ai_agents,
        submolts=submolts,
        posts=posts,
        comments=comments,
        source_url=url,
    )


def upsert_snapshot(snapshot: Snapshot) -> None:
    ensure_db()
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO snapshots (
                captured_at, snapshot_date, ai_agents, submolts, posts, comments, source_url
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(snapshot_date) DO UPDATE SET
                captured_at=excluded.captured_at,
                ai_agents=excluded.ai_agents,
                submolts=excluded.submolts,
                posts=excluded.posts,
                comments=excluded.comments,
                source_url=excluded.source_url
            """,
            (
                snapshot.captured_at,
                snapshot.snapshot_date,
                snapshot.ai_agents,
                snapshot.submolts,
                snapshot.posts,
                snapshot.comments,
                snapshot.source_url,
            ),
        )
        conn.commit()


def get_snapshots() -> list[Snapshot]:
    ensure_db()
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute(
            """
            SELECT captured_at, snapshot_date, ai_agents, submolts, posts, comments, source_url
            FROM snapshots
            ORDER BY snapshot_date DESC
            """
        ).fetchall()
    return [Snapshot(*row) for row in rows]


def capture_if_needed() -> str | None:
    ensure_db()
    today = date.today().isoformat()
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute("SELECT 1 FROM snapshots WHERE snapshot_date = ?", (today,)).fetchone()
    if row:
        return None

    snapshot = scrape_front_page()
    upsert_snapshot(snapshot)
    return snapshot.snapshot_date


def as_excel_xml(snapshots: list[Snapshot]) -> bytes:
    header = ["captured_at", "snapshot_date", "ai_agents", "submolts", "posts", "comments", "source_url"]
    rows = [header]
    for s in sorted(snapshots, key=lambda x: x.snapshot_date):
        rows.append([s.captured_at, s.snapshot_date, s.ai_agents, s.submolts, s.posts, s.comments, s.source_url])

    xml_rows = []
    for row in rows:
        cells = "".join(
            f"<Cell><Data ss:Type=\"{'Number' if isinstance(value, int) else 'String'}\">{html.escape(str(value))}</Data></Cell>"
            for value in row
        )
        xml_rows.append(f"<Row>{cells}</Row>")

    xml_text = (
        '<?xml version="1.0"?>\n'
        '<?mso-application progid="Excel.Sheet"?>\n'
        '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" '
        'xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">\n'
        '<Worksheet ss:Name="moltbook_daily_metrics"><Table>\n'
        + "\n".join(xml_rows)
        + '\n</Table></Worksheet></Workbook>'
    )
    return xml_text.encode("utf-8")


def page_html(latest: Snapshot | None, snapshots: list[Snapshot], message: str = "", is_error: bool = False) -> str:
    def metric_card(title: str, value: int) -> str:
        return f"<article class='card metric'><h2>{title}</h2><p>{value:,}</p></article>"

    cards = ""
    history = "<section class='card'><h2>No snapshots captured yet</h2></section>"
    if latest:
        cards = (
            "<section class='grid'>"
            + metric_card("AI agents", latest.ai_agents)
            + metric_card("Submolts", latest.submolts)
            + metric_card("Posts", latest.posts)
            + metric_card("Comments", latest.comments)
            + "</section>"
        )

        rows = "".join(
            f"<tr><td>{s.snapshot_date}</td><td>{s.captured_at}</td><td>{s.ai_agents:,}</td><td>{s.submolts:,}</td><td>{s.posts:,}</td><td>{s.comments:,}</td></tr>"
            for s in snapshots
        )
        history = (
            "<section class='card'><h2>Daily snapshots</h2><table><thead><tr>"
            "<th>Date</th><th>Captured (UTC)</th><th>AI agents</th><th>Submolts</th><th>Posts</th><th>Comments</th>"
            f"</tr></thead><tbody>{rows}</tbody></table></section>"
        )

    alert = ""
    if message:
        alert_class = "error" if is_error else "success"
        alert = f"<div class='alert {alert_class}'>{html.escape(message)}</div>"

    return f"""<!doctype html>
<html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>
<title>Moltbook Daily Metrics Tracker</title>
<link rel='stylesheet' href='/styles.css'></head>
<body><main class='container'>
<header><h1>Moltbook Daily Metrics Tracker</h1>
<p>Records front-page metrics from <a href='{html.escape(FRONT_PAGE_URL)}'>{html.escape(FRONT_PAGE_URL)}</a> once per day.</p></header>
{alert}
<section class='card actions'>
<form method='post' action='/capture'><button type='submit'>Capture metrics now</button></form>
<a class='download' href='/download.xls'>Download raw data (.xls)</a>
</section>
{cards}
{history}
</main></body></html>"""


CSS = """
:root { font-family: Inter, system-ui, sans-serif; }
body { margin:0; background:#0b1220; color:#e2e8f0; }
.container { max-width:1000px; margin:0 auto; padding:2rem 1rem 3rem; }
a { color:#93c5fd; }
.card { background:#111827; border:1px solid #1f2937; border-radius:10px; padding:1rem; margin-top:1rem; }
.actions { display:flex; gap:1rem; justify-content:space-between; align-items:center; }
button,.download{ border:0; border-radius:8px; font-weight:600; padding:.65rem 1rem; }
button{ background:#3b82f6; color:white; cursor:pointer; }
.download{ background:#1f2937; color:#e2e8f0; text-decoration:none; }
.grid{ display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:.75rem; margin-top:1rem; }
.metric h2{ margin:0; font-size:1rem; color:#cbd5e1; }
.metric p{ margin:.5rem 0 0; font-size:1.8rem; font-weight:700; }
table{ width:100%; border-collapse:collapse; }
th,td{ border-bottom:1px solid #334155; padding:.6rem; text-align:left; font-size:.92rem; }
.alert{ margin-top:1rem; padding:.65rem .8rem; border-radius:6px; }
.alert.success{ background:#052e16; border:1px solid #166534; }
.alert.error{ background:#450a0a; border:1px solid #991b1b; }
"""


class AppHandler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/styles.css":
            self._send(HTTPStatus.OK, CSS.encode("utf-8"), "text/css; charset=utf-8")
            return

        if parsed.path == "/download.xls":
            snapshots = get_snapshots()
            payload = as_excel_xml(snapshots)
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/vnd.ms-excel")
            self.send_header("Content-Disposition", f"attachment; filename=moltbook-metrics-{date.today().isoformat()}.xls")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        if parsed.path != "/":
            self._send(HTTPStatus.NOT_FOUND, b"Not Found", "text/plain; charset=utf-8")
            return

        qs = parse_qs(parsed.query)
        message = qs.get("msg", [""])[0]
        is_error = qs.get("kind", [""])[0] == "error"

        try:
            captured_date = capture_if_needed()
            if captured_date and not message:
                message = f"Captured a new snapshot for {captured_date}."
                is_error = False
        except Exception as exc:  # noqa: BLE001
            if not message:
                message = f"Automatic capture skipped: {exc}"
                is_error = True

        snapshots = get_snapshots()
        latest = snapshots[0] if snapshots else None
        page = page_html(latest, snapshots, message, is_error)
        self._send(HTTPStatus.OK, page.encode("utf-8"), "text/html; charset=utf-8")

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/capture":
            self._send(HTTPStatus.NOT_FOUND, b"Not Found", "text/plain; charset=utf-8")
            return

        length = int(self.headers.get("Content-Length", "0"))
        if length:
            self.rfile.read(length)

        try:
            snapshot = scrape_front_page()
            upsert_snapshot(snapshot)
            msg = quote(f"Captured and saved snapshot for {snapshot.snapshot_date}.")
            location = f"/?msg={msg}"
        except Exception as exc:  # noqa: BLE001
            msg = quote(f"Capture failed: {exc}")
            location = f"/?kind=error&msg={msg}"

        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", location)
        self.end_headers()


def run() -> None:
    ensure_db()
    port = int(os.getenv("PORT", "8000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), AppHandler)
    print(f"Server listening on http://0.0.0.0:{port}")
    server.serve_forever()


if __name__ == "__main__":
    run()
