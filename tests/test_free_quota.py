"""Daily limit on free cleanings (ghostmark.web.quota).

GHOSTMARK_FREE_CLEANS_PER_DAY=0 (default) keeps the historical behaviour.
With a limit, an HMAC-signed cookie (UTC day + counter, no IP, nothing
server-side) caps successful cleanings per browser -- files AND pasted text,
whether or not a watermark was found; past it POST /api/clean answers HTTP 402
with the existing batch checkout page. Re-cleaning or reprocessing the same
session is free, inspection / verification / receipts / downloads are never
limited, and an active paid lot (checked in the server's own commerce DB)
lifts the limit. Time is injected through the quota's clock."""

from __future__ import annotations

import io
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from ghostmark.web.app import create_app
from ghostmark.web.config import WebConfig
from ghostmark.web.quota import PASS_COOKIE, QUOTA_COOKIE

CS = "cs_test_quota"
PAID_AT = 1_800_000_000
SECRET = "unit-test-secret-not-a-real-key"
BASE = "https://markmyass.test"
DAY = 86_400


class FakeGateway:
    def __init__(self) -> None:
        self.sessions = {
            CS: {
                "id": CS, "mode": "payment", "payment_status": "paid", "amount_total": 199,
                "currency": "eur", "metadata": {"markmyass": "batch"}, "created": PAID_AT,
            }
        }

    def create_checkout_session(self, **kwargs):
        return "https://checkout.stripe.test/session"

    def retrieve_session(self, session_id):
        return self.sessions.get(session_id)


def _config(tmp_path, **kw) -> WebConfig:
    base = WebConfig(
        mode="hosted", base_path="/", public_url=BASE, session_ttl_seconds=600,
        rate_limit_per_minute=1000, max_concurrent_jobs=4, processing_timeout_seconds=30, max_upload_mb=10,
        stats_db_path=str(tmp_path / "stats.db"), batch_enabled=True, commerce_db_path=str(tmp_path / "commerce.db"),
        batch_price_cents=199, batch_max_files=5, free_cleans_per_day=1, quota_secret=SECRET,
    )
    return replace(base, **kw)


class Clock:
    def __init__(self, now: float) -> None:
        self.now = float(now)

    def __call__(self) -> float:
        return self.now


@pytest.fixture()
def tmp(tmp_path, monkeypatch):
    monkeypatch.setattr("ghostmark.web.batch.tempfile.gettempdir", lambda: str(tmp_path))
    return tmp_path


def _client(tmp, now=PAID_AT + 60, **kw):
    app = create_app(_config(tmp, **kw), batch_gateway=FakeGateway())
    client = TestClient(app, base_url=BASE)  # https, so Secure cookies round-trip
    client.__enter__()
    clock = Clock(now)
    if app.state.quota is not None:
        app.state.quota._now = clock
    app.state.batch._now = clock
    return client, clock


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color=(1, 2, 3)).save(buf, format="PNG")
    return buf.getvalue()


def _inspect(client, name="photo.png") -> str:
    resp = client.post("/api/inspect/file", files={"file": (name, _png(), "image/png")})
    assert resp.status_code == 200, resp.text
    return resp.json()["session_id"]


def _text_session(client, text="hello") -> str:
    resp = client.post("/api/inspect/text", json={"text": text})
    assert resp.status_code == 200, resp.text
    return resp.json()["session_id"]


def _clean(client, sid):
    return client.post(f"/api/clean/{sid}")


def _cleaned_session(client) -> str:
    sid = _inspect(client)
    assert _clean(client, sid).status_code == 200
    return sid


def test_limit_zero_is_unlimited_and_sets_no_cookie(tmp):
    client, _ = _client(tmp, free_cleans_per_day=0)
    assert client.app.state.quota is None
    for _ in range(3):
        resp = _clean(client, _inspect(client))
        assert resp.status_code == 200
        assert QUOTA_COOKIE not in resp.headers.get("set-cookie", "")
    sid = _text_session(client)
    assert _clean(client, sid).status_code == 200
    assert client.get(f"/api/download/{_cleaned_session(client)}").status_code == 200
    assert client.get("/api/free-quota/anything").json() == {"limit": 0, "allowed": True}


def test_first_file_clean_free_second_is_402_with_checkout_link(tmp):
    client, _ = _client(tmp)
    first = _clean(client, _inspect(client))
    assert first.status_code == 200
    cookie = first.headers["set-cookie"].lower()
    assert QUOTA_COOKIE in cookie and "httponly" in cookie and "samesite=lax" in cookie
    second = _clean(client, _inspect(client))
    assert second.status_code == 402
    body = second.json()
    assert body["code"] == "free_quota_used"
    assert body["checkout_url"] == f"{BASE}/batch"
    assert body["price_cents"] == 199 and body["credits"] == 5 and body["lot_hours"] == 24
    assert "set-cookie" not in second.headers


def test_pasted_text_clean_counts_in_both_directions(tmp):
    client, _ = _client(tmp)
    assert _clean(client, _text_session(client, f"hidden\u200btext")).status_code == 200
    assert _clean(client, _text_session(client)).status_code == 402  # text then text
    assert _clean(client, _inspect(client)).status_code == 402  # text then file

    other, _ = _client(tmp)
    assert _clean(other, _inspect(other)).status_code == 200
    blocked = _clean(other, _text_session(other))  # file then text
    assert blocked.status_code == 402 and blocked.json()["checkout_url"] == f"{BASE}/batch"


def test_file_without_any_detected_marking_still_counts(tmp):
    client, _ = _client(tmp)
    sid = _inspect(client)
    inspected = client.post("/api/inspect/file", files={"file": ("p.png", _png(), "image/png")}).json()
    assert not [d for d in inspected.get("detections", []) if d.get("status") == "detected"]
    assert _clean(client, sid).status_code == 200
    assert _clean(client, _inspect(client)).status_code == 402


def test_reclean_and_reprocess_of_the_same_session_are_free(tmp):
    client, _ = _client(tmp)
    sid = _inspect(client)
    assert _clean(client, sid).status_code == 200
    assert _clean(client, sid).status_code == 200  # re-clean, same session
    assert client.post(f"/api/reprocess/{sid}").status_code == 200  # deep reprocess, same session
    assert client.get(f"/api/download/{sid}?variant=reprocess").status_code == 200
    assert _clean(client, sid).status_code == 200
    assert _clean(client, _inspect(client)).status_code == 402  # but only that one session was free


def test_reprocess_without_cleaning_cannot_bypass_the_limit(tmp):
    client, _ = _client(tmp)
    assert _clean(client, _inspect(client)).status_code == 200
    sid = _inspect(client)  # never cleaned: reprocess would hand out a cleaned file
    resp = client.post(f"/api/reprocess/{sid}")
    assert resp.status_code == 402 and resp.json()["code"] == "free_quota_used"
    assert client.get(f"/api/download/{sid}?variant=reprocess").status_code == 400


def test_inspect_verify_receipt_and_download_are_never_limited(tmp):
    client, _ = _client(tmp)
    done = _cleaned_session(client)
    for _ in range(3):
        assert client.post("/api/inspect/file", files={"file": ("p.png", _png(), "image/png")}).status_code == 200
        assert client.post("/api/inspect/text", json={"text": "hello"}).status_code == 200
    assert client.post(f"/api/verify/{done}").status_code == 200
    assert client.get(f"/api/receipt/{done}/download?format=json").status_code == 200
    # /api/download never answers 402, even with the counter used up and no cookie at all.
    assert client.get(f"/api/download/{done}").status_code == 200
    client.cookies.clear()
    assert client.get(f"/api/download/{done}").status_code == 200
    assert QUOTA_COOKIE not in client.get(f"/api/download/{done}").headers.get("set-cookie", "")


def test_failed_clean_does_not_consume_a_credit(tmp):
    client, _ = _client(tmp)
    assert _clean(client, "does-not-exist").status_code in (400, 404)
    assert QUOTA_COOKIE not in client.cookies
    assert _clean(client, _inspect(client)).status_code == 200


def test_quota_resets_on_the_next_utc_day(tmp):
    client, clock = _client(tmp, now=PAID_AT)
    assert _clean(client, _inspect(client)).status_code == 200
    assert _clean(client, _inspect(client)).status_code == 402
    clock.now += DAY
    assert _clean(client, _inspect(client)).status_code == 200


def test_forged_cookie_is_ignored_and_does_not_unlock_more(tmp):
    client, clock = _client(tmp)
    assert _clean(client, _inspect(client)).status_code == 200
    day = client.cookies[QUOTA_COOKIE].split(".")[0]
    client.cookies.set(QUOTA_COOKIE, f"{day}.0.deadbeef.{'0' * 32}", domain="markmyass.test")
    # Bad signature == no cookie == a fresh counter, never a higher allowance.
    assert client.app.state.quota.check(_request_with(client), "x").new_cookie_value.split(".")[1] == "1"


def _request_with(client):
    class R:
        cookies = {k: v for k, v in client.cookies.items()}
    return R()


def test_free_quota_endpoint_preflight_does_not_consume(tmp):
    client, _ = _client(tmp)
    sid = _inspect(client)
    for _ in range(3):
        assert client.get(f"/api/free-quota/{sid}").json()["allowed"] is True
    assert _clean(client, sid).status_code == 200
    other = _inspect(client)
    info = client.get(f"/api/free-quota/{other}").json()
    assert info["allowed"] is False and info["checkout_url"] == f"{BASE}/batch"


def test_paid_lot_covers_five_cleanings_then_402_lot_exhausted(tmp):
    client, _ = _client(tmp)
    assert _clean(client, _inspect(client)).status_code == 200  # today's free clean
    blocked = _inspect(client)
    assert _clean(client, blocked).status_code == 402

    # Unknown / not-yet-verified lot: no pass.
    assert client.get(f"/api/free-quota/{blocked}", headers={"X-Batch-Session": CS}).json()["allowed"] is False
    assert PASS_COOKIE not in client.cookies

    # Paying customer: the lot is opened through the normal Stripe verification...
    assert client.post("/api/batch/verify", json={"session_id": CS}).status_code == 200
    info = client.get(f"/api/free-quota/{blocked}", headers={"X-Batch-Session": CS}).json()
    assert info == {"limit": 1, "allowed": True, "paid_lot": True, "cleanings_left": 5, "valid_until": PAID_AT + DAY}
    assert PASS_COOKIE in client.cookies
    # ...and the pass covers exactly 5 cleanings, files and pasted text alike, counted server side.
    first = _clean(client, blocked)
    assert first.status_code == 200 and first.json()["lot"]["cleanings_left"] == 4
    assert _clean(client, blocked).status_code == 200  # same session again: free, no second credit
    assert client.app.state.batch.cleanings_left(client.app.state.batch.store.get(CS)) == 4
    assert _clean(client, _inspect(client)).json()["lot"]["cleanings_left"] == 3
    assert _clean(client, _text_session(client)).json()["lot"]["cleanings_left"] == 2
    assert _clean(client, _inspect(client)).json()["lot"]["cleanings_left"] == 1
    assert _clean(client, _text_session(client)).json()["lot"]["cleanings_left"] == 0
    sixth = _clean(client, _inspect(client))
    assert sixth.status_code == 402
    body = sixth.json()
    assert body["code"] == "lot_exhausted" and body["lot"]["cleanings_left"] == 0 and body["lot"]["credits_total"] == 5
    assert body["lot"]["valid_until"] == PAID_AT + DAY and body["checkout_url"] == f"{BASE}/batch"
    # The counter is in the commerce DB, not in the cookie.
    feature = client.app.state.batch
    assert feature.cleanings_left(feature.store.get(CS)) == 0


def test_expired_lot_answers_402_lot_expired(tmp):
    client, clock = _client(tmp)
    assert _clean(client, _inspect(client)).status_code == 200
    assert client.post("/api/batch/verify", json={"session_id": CS}).status_code == 200
    sid = _inspect(client)
    assert client.get(f"/api/free-quota/{sid}", headers={"X-Batch-Session": CS}).json()["allowed"] is True
    clock.now = PAID_AT + DAY + 1  # past the lot's 24 hours (also a new UTC day: use a used-up counter)
    assert client.get(f"/api/free-quota/{sid}", headers={"X-Batch-Session": CS}).json().get("paid_lot") is None
    assert _clean(client, _inspect(client)).status_code == 200  # new day, 1 free
    expired = _clean(client, _inspect(client))
    assert expired.status_code == 402 and expired.json()["code"] == "lot_expired"
    assert expired.json()["lot"]["cleanings_left"] == 5  # unused cleanings are gone with the window


def test_finalized_batch_keeps_its_unused_cleanings(tmp):
    client, _ = _client(tmp)
    assert client.post("/api/batch/verify", json={"session_id": CS}).status_code == 200
    feature = client.app.state.batch
    assert feature.active_lot_expiry(CS) == PAID_AT + 24 * 3600
    feature.store.finalize(feature.store.get(CS)["id"])
    assert feature.active_lot_expiry(CS) == PAID_AT + 24 * 3600  # ZIP built, cleanings remain
    for _ in range(5):
        feature.store.consume(feature.store.get(CS)["id"], f"t{_}")
    assert feature.active_lot_expiry(CS) is None  # used up


def test_failed_clean_gives_the_lot_credit_back(tmp, monkeypatch):
    client, _ = _client(tmp)
    assert _clean(client, _inspect(client)).status_code == 200
    assert client.post("/api/batch/verify", json={"session_id": CS}).status_code == 200
    sid = _inspect(client)
    client.get(f"/api/free-quota/{sid}", headers={"X-Batch-Session": CS})

    def boom(*a, **k):
        raise RuntimeError("cleaner exploded")

    monkeypatch.setattr("ghostmark.web.app.clean_file", boom)
    assert _clean(client, sid).status_code == 400
    feature = client.app.state.batch
    assert feature.cleanings_left(feature.store.get(CS)) == 5  # reserved, then refunded


def test_quota_stays_off_without_secret_or_without_batch(tmp):
    no_secret, _ = _client(tmp, quota_secret="")
    assert no_secret.app.state.quota is None
    for _ in range(2):
        assert _clean(no_secret, _inspect(no_secret)).status_code == 200
    app = create_app(_config(tmp, batch_enabled=False))
    assert app.state.quota is None


def test_no_ip_or_identifier_in_cookie(tmp):
    client, _ = _client(tmp)
    resp = _clean(client, _inspect(client))
    value = client.cookies[QUOTA_COOKIE]
    assert "testclient" not in value and "127.0.0.1" not in value
    assert len(value.split(".")) == 4  # day.count.tag.signature
    assert resp.status_code == 200


def test_frontend_wiring_and_bilingual_message():
    from pathlib import Path

    static = Path(__file__).resolve().parents[1] / "src" / "ghostmark" / "web" / "static"
    js = (static / "app.js").read_text(encoding="utf-8")
    assert "Votre nettoyage gratuit du jour est utilisé" in js and "Your free clean for today is used" in js
    # The 402 of /api/clean opens a modal dialog (file and text modes share doClean);
    # behaviour is covered in tests/test_quota_modal.py.
    assert "resp.status === 402" in js and js.count("showQuotaUsed(body)") >= 2
    # Downloads are plain navigations again: no pre-flight any more.
    assert "guardedDownload" not in js and "api/free-quota" not in js
    assert "window.location.href = API.download(state.sessionId)" in js
    assert "api/free-quota/lot" in (static / "batch.js").read_text(encoding="utf-8")
    assert "sessionStorage" not in js


# -- end-to-end behind a TLS-terminating reverse proxy (Caddy) ---------------------------


class _BrowserJar:
    """Minimal browser model for an https origin whose TLS is terminated by a proxy.

    The app itself only ever sees plain http (X-Forwarded-Proto: https), but the
    browser talks https, so it keeps ``Secure`` cookies and sends them back.
    Reads the raw Set-Cookie headers, as a browser would."""

    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.cookies: dict[str, str] = {}

    def request(self, method: str, url: str, **kw):
        headers = {"X-Forwarded-Proto": "https", "X-Forwarded-For": "203.0.113.9"}
        if self.cookies:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        resp = self.client.request(method, url, headers=headers, cookies=None, **kw)
        for raw in resp.headers.get_list("set-cookie"):
            name, _, rest = raw.split(";", 1)[0].partition("=")
            self.cookies[name.strip()] = rest
        return resp


def test_behind_https_proxy_second_clean_is_402_with_gm_q_on_the_clean_response(tmp):
    app = create_app(_config(tmp), batch_gateway=FakeGateway())
    plain_http = TestClient(app, base_url="http://127.0.0.1:8765")  # what the app sees behind Caddy
    plain_http.__enter__()
    assert app.state.quota is not None and app.state.quota.limit == 1
    browser = _BrowserJar(plain_http)

    def clean_new_file():
        up = browser.request("POST", "/api/inspect/file", files={"file": ("a.png", _png(), "image/png")})
        return browser.request("POST", f"/api/clean/{up.json()['session_id']}")

    first = clean_new_file()
    assert first.status_code == 200
    raw = first.headers.get_list("set-cookie")
    assert any(c.startswith(f"{QUOTA_COOKIE}=") and "Secure" in c for c in raw), raw
    assert QUOTA_COOKIE in browser.cookies
    second = clean_new_file()
    assert second.status_code == 402 and second.json()["code"] == "free_quota_used"


def test_startup_logs_quota_state(tmp, caplog):
    with caplog.at_level("INFO", logger="ghostmark.web.quota"):
        create_app(_config(tmp), batch_gateway=FakeGateway())
    assert "free quota enabled: limit=1" in caplog.text
