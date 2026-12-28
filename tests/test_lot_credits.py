"""The paid lot: 5 cleanings for 24 hours (EUR 1.99), counted server side.

Covers GHOSTMARK_LOT_HOURS / GHOSTMARK_BATCH_MAX_FILES (and the legacy
GHOSTMARK_LOT_DAYS), the per-Stripe-session counter in commerce.db, the batch page
sharing the same credits, the recovery link /batch/recover, the migration of old
databases and the wording of every text (no leftover "50 files" / "7 days")."""

from __future__ import annotations

import io
import re
import sqlite3
import threading
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from ghostmark.web.app import create_app
from ghostmark.web.batch import PaymentStore
from ghostmark.web.config import WebConfig, load_config
from ghostmark.web.quota import PASS_COOKIE

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "ghostmark" / "web" / "static"
CS = "cs_test_credits"
PAID_AT = 1_800_000_000
SECRET = "unit-test-secret-not-a-real-key"
BASE = "https://markmyass.test"
HOUR = 3600
DAY = 24 * HOUR


def _session(**kw):
    s = {"id": CS, "mode": "payment", "payment_status": "paid", "amount_total": 199, "currency": "eur",
         "metadata": {"markmyass": "batch"}, "created": PAID_AT}
    s.update(kw)
    return s


class FakeGateway:
    def __init__(self) -> None:
        self.sessions = {CS: _session()}
        self.calls = 0

    def create_checkout_session(self, **kwargs):
        return "https://checkout.stripe.test/session"

    def retrieve_session(self, session_id):
        self.calls += 1
        return self.sessions.get(session_id)


class Clock:
    def __init__(self, now):
        self.now = float(now)

    def __call__(self):
        return self.now


@pytest.fixture()
def tmp(tmp_path, monkeypatch):
    monkeypatch.setattr("ghostmark.web.batch.tempfile.gettempdir", lambda: str(tmp_path))
    return tmp_path


def _config(tmp_path, **kw) -> WebConfig:
    base = WebConfig(
        mode="hosted", base_path="/", public_url=BASE, session_ttl_seconds=600,
        rate_limit_per_minute=1000, max_concurrent_jobs=4, processing_timeout_seconds=30, max_upload_mb=10,
        stats_db_path=str(tmp_path / "stats.db"), batch_enabled=True, commerce_db_path=str(tmp_path / "commerce.db"),
        batch_price_cents=199, free_cleans_per_day=1, quota_secret=SECRET,
    )
    return replace(base, **kw)


def _client(tmp, now=PAID_AT + 60, **kw):
    gw = FakeGateway()
    app = create_app(_config(tmp, **kw), batch_gateway=gw)
    client = TestClient(app, base_url=BASE, follow_redirects=False)
    client.__enter__()
    clock = Clock(now)
    if app.state.quota is not None:
        app.state.quota._now = clock
    app.state.batch._now = clock
    return client, clock, gw


def _other_browser(client) -> TestClient:
    other = TestClient(client.app, base_url=BASE, follow_redirects=False)  # empty cookie jar
    other.__enter__()
    return other


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color=(1, 2, 3)).save(buf, format="PNG")
    return buf.getvalue()


def _clean(client, text=False):
    if text:
        sid = client.post("/api/inspect/text", json={"text": "hello"}).json()["session_id"]
    else:
        sid = client.post("/api/inspect/file", files={"file": ("p.png", _png(), "image/png")}).json()["session_id"]
    return client.post(f"/api/clean/{sid}")


def _buy(client):
    """The customer lands on the success page: Stripe verification + pass cookie."""

    assert client.post("/api/batch/verify", json={"session_id": CS}).status_code == 200
    assert client.get("/api/free-quota/lot", headers={"X-Batch-Session": CS}).json()["paid_lot"] is True


def _left(client) -> int:
    feature = client.app.state.batch
    return feature.cleanings_left(feature.store.get(CS))


def _upload(client, name="b.png"):
    return client.post("/api/batch/files", headers={"X-Batch-Session": CS}, files={"file": (name, _png(), "image/png")})


# -- configuration ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("env", "hours"),
    [
        ({}, 24), ({"GHOSTMARK_LOT_HOURS": ""}, 24), ({"GHOSTMARK_LOT_HOURS": "48"}, 48),
        ({"GHOSTMARK_LOT_HOURS": "1"}, 1), ({"GHOSTMARK_LOT_HOURS": "72"}, 72),
        ({"GHOSTMARK_LOT_HOURS": "0"}, 1), ({"GHOSTMARK_LOT_HOURS": "-5"}, 1), ({"GHOSTMARK_LOT_HOURS": "999"}, 72),
        ({"GHOSTMARK_LOT_HOURS": "abc"}, 24),
        # legacy variable still honoured when the new one is absent (days x 24, capped at 72)
        ({"GHOSTMARK_LOT_DAYS": "2"}, 48), ({"GHOSTMARK_LOT_DAYS": "1"}, 24), ({"GHOSTMARK_LOT_DAYS": "7"}, 72),
        ({"GHOSTMARK_LOT_DAYS": "x"}, 24),
        ({"GHOSTMARK_LOT_DAYS": "2", "GHOSTMARK_LOT_HOURS": "6"}, 6),  # the new variable wins
    ],
)
def test_lot_hours_env(monkeypatch, env, hours):
    for name in ("GHOSTMARK_LOT_HOURS", "GHOSTMARK_LOT_DAYS"):
        monkeypatch.delenv(name, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert load_config().lot_hours == hours


@pytest.mark.parametrize(("raw", "expected"), [(None, 5), ("", 5), ("3", 3), ("12", 12), ("0", 1), ("500", 50), ("x", 5)])
def test_credits_default_is_five(monkeypatch, raw, expected):
    monkeypatch.delenv("GHOSTMARK_BATCH_MAX_FILES", raising=False)
    if raw is not None:
        monkeypatch.setenv("GHOSTMARK_BATCH_MAX_FILES", raw)
    assert load_config().batch_max_files == expected


def test_offer_and_lot_report_five_cleanings_for_24_hours(tmp):
    client, clock, _ = _client(tmp)
    offer = client.get("/api/batch/offer").json()
    assert offer["credits"] == 5 and offer["max_files"] == 5 and offer["window_hours"] == 24 and offer["price_cents"] == 199
    lot = client.post("/api/batch/verify", json={"session_id": CS}).json()
    assert lot["credits_total"] == 5 and lot["cleanings_left"] == 5 and lot["valid_until"] == PAID_AT + DAY
    clock.now = PAID_AT + DAY + 1
    resp = client.post("/api/batch/verify", json={"session_id": CS})
    assert resp.status_code == 410 and "within 24 hours of payment" in resp.json()["detail"]


def test_custom_hours_and_credits_apply(tmp):
    client, clock, _ = _client(tmp, lot_hours=48, batch_max_files=3)
    assert client.get("/api/batch/offer").json()["window_hours"] == 48
    lot = client.post("/api/batch/verify", json={"session_id": CS}).json()
    assert lot["credits_total"] == 3 and lot["valid_until"] == PAID_AT + 2 * DAY
    clock.now = PAID_AT + 47 * HOUR
    assert client.post("/api/batch/verify", json={"session_id": CS}).status_code == 200
    clock.now = PAID_AT + 49 * HOUR
    assert client.post("/api/batch/verify", json={"session_id": CS}).status_code == 410


# -- the counter (server side, per Stripe session) --------------------------------------------------


def test_counter_lives_in_commerce_db_not_in_the_cookie(tmp):
    client, _, _ = _client(tmp)
    assert _clean(client).status_code == 200  # today's free clean
    _buy(client)
    cookie = client.cookies[PASS_COOKIE]
    assert _clean(client).json()["lot"]["cleanings_left"] == 4
    assert client.cookies[PASS_COOKIE] == cookie  # nothing about the count travels in the cookie
    payment_id, expiry = cookie.split(".")[:2]
    assert payment_id == str(client.app.state.batch.store.get(CS)["id"]) and int(expiry) == PAID_AT + DAY
    assert CS not in cookie
    with sqlite3.connect(tmp / "commerce.db") as conn:
        used = conn.execute("SELECT credits_used, credits_total FROM batch_payments").fetchone()
        assert used == (1, 5)
        assert conn.execute("SELECT COUNT(*) FROM lot_cleans").fetchone()[0] == 1


def test_five_cleanings_files_and_texts_then_lot_exhausted_popup_payload(tmp):
    client, _, _ = _client(tmp)
    assert _clean(client).status_code == 200
    _buy(client)
    left = [_clean(client, text=bool(i % 2)).json()["lot"]["cleanings_left"] for i in range(5)]
    assert left == [4, 3, 2, 1, 0]
    resp = _clean(client)
    body = resp.json()
    assert resp.status_code == 402 and body["code"] == "lot_exhausted"
    assert body["lot"] == {"credits_total": 5, "cleanings_left": 0, "valid_until": PAID_AT + DAY}
    assert body["credits"] == 5 and body["lot_hours"] == 24 and body["checkout_url"] == f"{BASE}/batch"


def test_same_session_reclean_and_reprocess_are_free(tmp):
    client, _, _ = _client(tmp)
    assert _clean(client).status_code == 200
    _buy(client)
    sid = client.post("/api/inspect/file", files={"file": ("p.png", _png(), "image/png")}).json()["session_id"]
    assert client.post(f"/api/clean/{sid}").status_code == 200 and _left(client) == 4
    assert client.post(f"/api/clean/{sid}").status_code == 200  # re-clean
    assert client.post(f"/api/reprocess/{sid}").status_code == 200  # reprocess of the same session
    assert _left(client) == 4
    # Reprocessing a session that was never cleaned IS a cleaning.
    other = client.post("/api/inspect/file", files={"file": ("q.png", _png(), "image/png")}).json()["session_id"]
    assert client.post(f"/api/reprocess/{other}").status_code == 200 and _left(client) == 3


def test_a_failed_cleaning_costs_nothing(tmp, monkeypatch):
    client, _, _ = _client(tmp)
    assert _clean(client).status_code == 200
    _buy(client)

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr("ghostmark.web.app.clean_file", boom)
    assert _clean(client).status_code == 400
    assert _left(client) == 5


def test_expired_lot_402_and_the_pass_cookie_cannot_extend_it(tmp):
    client, clock, _ = _client(tmp)
    assert _clean(client).status_code == 200
    _buy(client)
    clock.now = PAID_AT + DAY + 1  # also a new UTC day: one free clean again
    assert _clean(client).status_code == 200
    resp = _clean(client)
    assert resp.status_code == 402 and resp.json()["code"] == "lot_expired"
    assert resp.json()["lot"]["valid_until"] == PAID_AT + DAY


def test_forged_or_foreign_pass_covers_nothing(tmp):
    client, _, _ = _client(tmp)
    assert _clean(client).status_code == 200
    _buy(client)
    other = _other_browser(client)
    assert _clean(other).status_code == 200
    other.cookies.set(PASS_COOKIE, "1.1800086400.deadbeef")  # wrong signature
    assert _clean(other).json()["code"] == "free_quota_used"
    assert _left(client) == 5


def test_last_credit_goes_to_exactly_one_of_many_concurrent_requests(tmp):
    store = PaymentStore(str(tmp / "c.db"), default_credits=1)
    row = store.open_lot("cs_race", paid_at=PAID_AT, now=PAID_AT)
    outcomes: list[str] = []
    barrier = threading.Barrier(12)

    def worker(i):
        barrier.wait()
        outcomes.append(store.consume(int(row["id"]), f"t{i}"))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert outcomes.count("ok") == 1 and outcomes.count("exhausted") == 11
    assert store.get("cs_race")["credits_used"] == 1
    assert store.consume(int(row["id"]), "t0") in ("already", "exhausted")


def test_refund_is_idempotent_and_never_goes_negative(tmp):
    store = PaymentStore(str(tmp / "c.db"), default_credits=2)
    pid = int(store.open_lot("cs_r", paid_at=PAID_AT, now=PAID_AT)["id"])
    assert store.consume(pid, "a") == "ok" and store.consume(pid, "a") == "already"
    store.refund(pid, "a")
    store.refund(pid, "a")
    store.refund(pid, "never-counted")
    assert store.get_by_id(pid)["credits_used"] == 0


# -- the batch page uses the same credits -------------------------------------------------------------


def test_batch_page_files_use_the_same_five_cleanings(tmp):
    client, _, _ = _client(tmp)
    _buy(client)
    first = _upload(client)
    assert first.status_code == 200 and first.json()["cleanings_left"] == 4 and first.json()["valid_until"] == PAID_AT + DAY
    # Removing a file gives its cleaning back (replacing a file costs nothing extra).
    removed = client.delete(f"/api/batch/files/{first.json()['key']}", headers={"X-Batch-Session": CS})
    assert removed.status_code == 200 and removed.json()["cleanings_left"] == 5
    for _i in range(5):
        assert _upload(client).status_code == 200
    assert _left(client) == 0
    resp = _upload(client)
    assert resp.status_code == 409 and resp.headers["x-batch-error"] in ("lot_full", "lot_exhausted")


def test_credits_spent_in_the_single_tool_are_not_available_to_the_batch_page(tmp):
    client, _, _ = _client(tmp, batch_max_files=2)
    assert _clean(client).status_code == 200
    _buy(client)
    assert _clean(client).status_code == 200 and _clean(client).status_code == 200
    resp = _upload(client)
    assert resp.status_code == 409 and resp.headers["x-batch-error"] == "lot_exhausted"


def test_failed_batch_upload_gives_the_credit_back(tmp, monkeypatch):
    client, _, _ = _client(tmp)
    _buy(client)

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr("ghostmark.web.batch.clean_file", boom)
    assert _upload(client).status_code == 400
    assert _left(client) == 5


# -- recovery link ---------------------------------------------------------------------------------------


def test_recover_restores_access_in_another_browser_and_shares_the_counter(tmp):
    client, _, _ = _client(tmp)
    assert _clean(client).status_code == 200
    _buy(client)
    assert _clean(client).status_code == 200 and _clean(client).status_code == 200  # 3 left
    other = _other_browser(client)
    assert _clean(other).status_code == 200  # its own free clean of the day
    assert _clean(other).status_code == 402
    resp = other.get(f"/batch/recover?session_id={CS}")
    assert resp.status_code == 303 and resp.headers["location"] == f"/batch?session_id={CS}&recovered=1"
    cookie = resp.headers["set-cookie"]
    assert cookie.startswith(f"{PASS_COOKIE}=") and "HttpOnly" in cookie and "Secure" in cookie
    assert f"Max-Age={DAY - 60 + 2 * DAY}" in cookie  # until the end of the lot + 2 days of grace
    for expected in (2, 1, 0):  # the remaining 3 cleanings are the same pool
        assert _clean(other).json()["lot"]["cleanings_left"] == expected
    assert _clean(other).json()["code"] == "lot_exhausted"


def test_recover_works_when_the_lot_was_never_opened_here(tmp):
    client, _, gw = _client(tmp)
    resp = client.get(f"/batch/recover?session_id={CS}")  # straight to recovery: Stripe is asked once
    assert resp.status_code == 303 and "recovered=1" in resp.headers["location"] and gw.calls == 1
    assert PASS_COOKIE in resp.headers["set-cookie"]
    client.get(f"/batch/recover?session_id={CS}")
    assert gw.calls == 1  # known now: no second Stripe call


@pytest.mark.parametrize(
    "case", ["unpaid", "unknown", "wrong_offer", "expired", "exhausted", "bad_format", "empty", "not_cs"]
)
def test_recover_refuses_and_sets_nothing(tmp, case):
    client, clock, gw = _client(tmp)
    sid = CS
    if case == "unpaid":
        gw.sessions[CS] = _session(payment_status="unpaid")
    elif case == "unknown":
        sid = "cs_test_unknown"
    elif case == "wrong_offer":
        gw.sessions[CS] = _session(amount_total=5)
    elif case == "expired":
        _buy(client)
        clock.now = PAID_AT + DAY + 1
    elif case == "exhausted":
        _buy(client)
        feature = client.app.state.batch
        for i in range(5):
            feature.store.consume(feature.store.get(CS)["id"], f"x{i}")
    elif case == "bad_format":
        sid = "cs_../../etc/passwd"
    elif case == "empty":
        sid = ""
    elif case == "not_cs":
        sid = "pi_123"
    calls = gw.calls
    resp = client.get("/batch/recover", params={"session_id": sid})
    assert resp.status_code == 303 and resp.headers["location"] == "/batch?recover=failed"
    assert "set-cookie" not in resp.headers
    if case in ("bad_format", "empty", "not_cs"):
        assert gw.calls == calls  # never reaches Stripe


def test_recover_after_the_batch_zip_still_works_while_cleanings_remain(tmp):
    client, _, _ = _client(tmp)
    _buy(client)
    feature = client.app.state.batch
    feature.store.finalize(feature.store.get(CS)["id"])
    assert client.get(f"/batch/recover?session_id={CS}").headers["location"].endswith("recovered=1")


def test_recover_respects_the_base_path_and_works_without_quota(tmp):
    client, _, _ = _client(tmp, base_path="/ghostmark/")
    client.post("/api/batch/verify", json={"session_id": CS})
    resp = client.get(f"/batch/recover?session_id={CS}")  # the proxy strips the prefix
    assert resp.headers["location"].startswith("/ghostmark/batch?session_id=")
    (tmp / "x").mkdir()
    off, _, _ = _client(tmp / "x", free_cleans_per_day=0)
    off.post("/api/batch/verify", json={"session_id": CS})
    resp = off.get(f"/batch/recover?session_id={CS}")
    assert "recovered=1" in resp.headers["location"] and "set-cookie" not in resp.headers


# -- migration of an existing commerce.db ---------------------------------------------------------------


def test_old_database_gets_credits_without_losing_payments(tmp):
    db = tmp / "old.db"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE batch_payments (id INTEGER PRIMARY KEY, stripe_session_id TEXT NOT NULL UNIQUE,"
            " status TEXT NOT NULL CHECK (status IN ('paid','processing','finalized')), created_at REAL NOT NULL,"
            " finalized_at REAL, paid_at REAL)"
        )
        conn.execute("INSERT INTO batch_payments VALUES (1, 'cs_open', 'paid', 1, NULL, 1)")
        conn.execute("INSERT INTO batch_payments VALUES (2, 'cs_done', 'finalized', 1, 2, 1)")
    for _ in range(2):  # the migration is idempotent
        store = PaymentStore(str(db), default_credits=5)
    assert (store.get("cs_open")["credits_total"], store.get("cs_open")["credits_used"]) == (5, 0)
    assert (store.get("cs_done")["credits_total"], store.get("cs_done")["status"]) == (0, "finalized")  # already spent


# -- texts: nothing about 50 files or 7 days is left -----------------------------------------------------


def _fr_dict() -> dict[str, str]:
    src = (STATIC / "i18n-fr.js").read_text(encoding="utf-8")
    block = src[src.index("var dict = {"): src.index("var reprocessProfilesFr")]
    return dict(re.findall(r'"([\w.]+)"\s*:\s*"((?:[^"\\]|\\.)*)"', block))


def _plain(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html))


OLD_OFFER = re.compile(
    r"2\s*(?:to|à|–)\s*50|up to 50|jusqu'à 50|\b50 (?:files|fichiers|images)|\b7 (?:days|jours)|7 d\b|168 h|"
    r"GHOSTMARK_LOT_DAYS, 7|plus de 50",
    re.IGNORECASE,
)


def test_no_mention_of_50_files_or_7_days_in_shipped_texts():
    for name in ("batch.html", "batch.js", "legal.html", "privacy.html", "index.html", "app.js", "i18n-fr.js", "style.css"):
        text = (STATIC / name).read_text(encoding="utf-8")
        assert not OLD_OFFER.findall(text), (name, OLD_OFFER.findall(text))
    for name in ("README.md", "PRIVACY.md", "CHANGELOG.md", "docker-compose.prod.yml"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert not OLD_OFFER.findall(text), (name, OLD_OFFER.findall(text))
    for name in ("batch.py", "quota.py", "config.py", "seo.py", "app.py"):
        text = (ROOT / "src" / "ghostmark" / "web" / name).read_text(encoding="utf-8")
        assert not OLD_OFFER.findall(text), (name, OLD_OFFER.findall(text))


def test_pages_say_5_cleanings_24_h_for_1_99():
    fr, html = _fr_dict(), (STATIC / "batch.html").read_text(encoding="utf-8")
    assert _plain(re.search(r'data-i18n="batch.h1">(.*?)</h1>', html, re.S).group(1)) == "5 cleanings for 24 h for €1.99"
    assert _plain(fr["batch.h1"]) == "5 nettoyages pendant 24 h pour 1,99 €"
    assert "5 nettoyages pendant 24 h pour 1,99 €" in _plain(fr["batch.buy.lead"])
    assert "5 cleanings for 24 h for €1.99" in _plain(html)
    legal_fr = fr["legal.a3.p"]
    assert "5 nettoyages" in legal_fr and "24 heures" in legal_fr and "1,99 €" in legal_fr
    for key in ("batch.recover.title", "batch.recover.text", "batch.recover.copy", "batch.err.lot_exhausted"):
        assert key in fr
    assert fr["batch.recover.title"] == "Conservez ce lien pour retrouver votre accès"
    js = (STATIC / "batch.js").read_text(encoding="utf-8")
    assert "MMA.lotStatusText(" in js and 'set("offer-hours", String(offer.window_hours))' in js
    app_js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "lot_exhausted" in app_js and "lot_expired" in app_js and "showLotLeft(data.lot)" in app_js
