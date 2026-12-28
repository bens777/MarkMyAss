"""Direct checkout links, purchase source (`src`) and the optional question.

Stripe is always a fake here: no network call, no real key."""

from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest
import stripe
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from ghostmark.cli import app as cli
from ghostmark.web.app import create_app
from ghostmark.web.batch import CHECKOUT_SOURCES, StripeGateway
from ghostmark.web.config import WebConfig, load_config
from ghostmark.web.survey import ANSWERS

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "ghostmark" / "web" / "static"
BASE = "https://markmyass.test"
_NODE = shutil.which("node")


class FakeGateway:
    def __init__(self) -> None:
        self.created: list[dict] = []
        self.metadata = {"markmyass": "batch"}

    def create_checkout_session(self, **kwargs):
        self.created.append(kwargs)
        return "https://checkout.stripe.test/session"

    def retrieve_session(self, session_id):
        if session_id == "cs_unpaid":
            return None
        return {"id": session_id, "mode": "payment", "payment_status": "paid", "amount_total": 199,
                "currency": "eur", "metadata": self.metadata, "created": 1_800_000_000}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr("ghostmark.web.batch.tempfile.gettempdir", lambda: str(tmp_path))
    gateway = FakeGateway()
    app = create_app(
        WebConfig(
            mode="hosted", base_path="/", public_url=BASE, session_ttl_seconds=600, rate_limit_per_minute=1000,
            max_concurrent_jobs=4, processing_timeout_seconds=30, max_upload_mb=10,
            stats_db_path=str(tmp_path / "stats.db"), batch_enabled=True, commerce_db_path=str(tmp_path / "commerce.db"),
        ),
        batch_gateway=gateway,
    )
    app.state.batch._now = lambda: 1_800_000_100.0
    with TestClient(app) as client:
        yield client, gateway, tmp_path / "commerce.db"


# --- source and return page -------------------------------------------------------------


@pytest.mark.parametrize(("src", "path"), CHECKOUT_SOURCES.items())
def test_known_source_is_recorded_and_sets_the_cancel_page(env, src, path):
    client, gateway, _ = env
    assert client.post("/api/batch/checkout", json={"src": src, "locale": "fr"}).status_code == 200
    call = gateway.created[-1]
    assert call["src"] == src and call["cancel_url"] == BASE + path and call["locale"] == "fr"
    assert call["success_url"] == f"{BASE}/batch?session_id={{CHECKOUT_SESSION_ID}}"


@pytest.mark.parametrize("src", ["nope", "https://evil.test", "", None, 7, ["batch"], {"a": 1}])
def test_unknown_source_is_ignored_and_never_blocks_the_purchase(env, src):
    client, gateway, _ = env
    assert client.post("/api/batch/checkout", json={"src": src}).status_code == 200
    assert gateway.created[-1]["src"] is None and gateway.created[-1]["cancel_url"] == f"{BASE}/batch"


@pytest.mark.parametrize(("src", "expected"), [
    ("shopify_fr", {"markmyass": "batch", "src": "shopify_fr"}), (None, {"markmyass": "batch"}),
])
def test_source_reaches_the_session_and_the_payment_in_stripe(monkeypatch, src, expected):
    sent = {}
    monkeypatch.setattr(stripe.checkout.Session, "create", lambda **kw: sent.update(kw) or {"url": "https://x.test"})
    gateway = StripeGateway(secret_key="sk_test_dummy", price_id="price_dummy")
    gateway.create_checkout_session(success_url="https://a.test", cancel_url="https://b.test", locale="fr", src=src)
    assert sent["metadata"] == expected and sent["payment_intent_data"] == {"metadata": expected}


def test_a_payment_with_a_source_opens_five_cleanings(env):
    client, gateway, _ = env
    gateway.metadata = {"markmyass": "batch", "src": "instagram_en"}
    lot = client.post("/api/batch/verify", json={"session_id": "cs_new"}).json()
    assert lot["cleanings_left"] == 5 and lot["window_hours"] == 24


# --- mandatory terms-of-sale box ------------------------------------------------------------


def _checkout_call(tmp_path, monkeypatch, *, consent, locale, src=None):
    """What the real gateway sends to Stripe, through the whole app (SDK call replaced)."""

    sent = {}
    monkeypatch.setattr(stripe.checkout.Session, "create", lambda **kw: sent.update(kw) or {"url": "https://x.test"})
    config = WebConfig(
        mode="hosted", base_path="/", public_url=BASE, session_ttl_seconds=600, rate_limit_per_minute=1000,
        max_concurrent_jobs=4, processing_timeout_seconds=30, max_upload_mb=10, stats_db_path=str(tmp_path / "stats.db"),
        batch_enabled=True, commerce_db_path=str(tmp_path / "commerce.db"), stripe_secret_key="sk_test_dummy",
        stripe_price_id="price_dummy", stripe_terms_consent=consent,
    )
    with TestClient(create_app(config)) as client:
        assert client.post("/api/batch/checkout", json={"locale": locale, "src": src}).status_code == 200
    return sent


@pytest.mark.parametrize("src", ["batch", "instagram_fr", None])
@pytest.mark.parametrize(("locale", "message"), [
    ("fr", f"J'accepte les [CGV]({BASE}/legal). Je demande l'accès immédiat à mes 5 nettoyages et je reconnais "
           "perdre mon droit de rétractation dès que cet accès commence."),
    ("en", f"I accept the [terms of sale]({BASE}/legal). I request immediate access to my 5 cleanings and acknowledge "
           "that I lose my right of withdrawal as soon as this access begins."),
])
def test_terms_box_is_required_for_every_purchase_when_enabled(tmp_path, monkeypatch, locale, message, src):
    sent = _checkout_call(tmp_path, monkeypatch, consent=True, locale=locale, src=src)
    assert sent["consent_collection"] == {"terms_of_service": "required"}
    assert sent["custom_text"] == {"terms_of_service_acceptance": {"message": message}}
    assert len(message) <= 1200  # Stripe's limit


def test_terms_box_is_absent_by_default(tmp_path, monkeypatch):
    sent = _checkout_call(tmp_path, monkeypatch, consent=False, locale="fr")
    assert "consent_collection" not in sent and "custom_text" not in sent
    monkeypatch.delenv("GHOSTMARK_STRIPE_TERMS_CONSENT", raising=False)
    assert load_config().stripe_terms_consent is False
    monkeypatch.setenv("GHOSTMARK_STRIPE_TERMS_CONSENT", "true")
    assert load_config().stripe_terms_consent is True


# --- the optional question ------------------------------------------------------------------


def _totals(db):
    with sqlite3.connect(db) as conn:
        return conn.execute("SELECT * FROM survey_totals ORDER BY src, answer").fetchall()


def _answer(client, answer, session="cs_a"):
    return client.post("/api/batch/survey", json={"answer": answer}, headers={"X-Batch-Session": session})


def test_answer_is_counted_once_and_only_as_an_anonymous_total(env):
    client, gateway, db = env
    gateway.metadata = {"markmyass": "batch", "src": "shopify_fr"}
    assert client.post("/api/batch/verify", json={"session_id": "cs_a"}).json()["ask_survey"] is True
    assert _answer(client, "product_photo").status_code == 200
    assert _answer(client, "other").status_code == 200  # a second answer changes nothing
    assert client.post("/api/batch/verify", json={"session_id": "cs_a"}).json()["ask_survey"] is False
    gateway.metadata = {"markmyass": "batch", "src": "made-up"}  # an old or foreign label
    client.post("/api/batch/verify", json={"session_id": "cs_b"})
    _answer(client, "ai_image", "cs_b")
    assert _totals(db) == [("2027-01-15", "", "ai_image", 1), ("2027-01-15", "shopify_fr", "product_photo", 1)]


def test_answer_needs_a_verified_payment_and_a_known_choice(env):
    client, _, db = env
    assert _answer(client, "other", "cs_unpaid").status_code == 402
    client.post("/api/batch/verify", json={"session_id": "cs_a"})
    assert _answer(client, "free text").status_code == 400
    assert _totals(db) == []


def test_choices_match_the_page_and_the_box_starts_hidden():
    html = (STATIC / "batch.html").read_text(encoding="utf-8")
    assert [a for a in ANSWERS if f'data-survey="{a}"' in html] == list(ANSWERS)
    assert html.count("data-survey=") == len(ANSWERS)
    assert 'class="recover-box hidden" id="survey"' in html


def test_survey_command_prints_the_totals(env):
    client, _, db = env
    client.post("/api/batch/verify", json={"session_id": "cs_a"})
    _answer(client, "edited_photo")
    result = CliRunner().invoke(cli, ["survey"], env={"GHOSTMARK_COMMERCE_DB": str(db)})
    assert result.exit_code == 0
    lines = [line.split() for line in result.output.splitlines()]
    assert ["edited_photo", "1"] in lines and ["total", "1"] in lines and ["unknown", "edited_photo", "1"] in lines


# --- the browser script -----------------------------------------------------------------------


_HARNESS = """
const fs = require("fs");
const mode = process.argv[2];
const attrs = { "data-checkout-src": "shopify_fr", "data-checkout-locale": "fr" };
const link = { href: "https://site.test/batch", on: {},
  getAttribute: (k) => attrs[k] ?? null, setAttribute: (k, v) => { attrs[k] = v; },
  removeAttribute: (k) => { delete attrs[k]; }, addEventListener(t, f) { this.on[t] = f; } };
const calls = [];
global.window = { location: { href: "" }, addEventListener() {} };
global.document = { querySelectorAll: () => [link] };
global.fetch = async (url, init) => {
  calls.push([url, JSON.parse(init.body)]);
  if (mode === "network") throw new Error("offline");
  return { ok: mode !== "refused", status: 502, json: async () => ({ url: mode === "badurl" ? "javascript:1" : "https://pay.test/s" }) };
};
eval(fs.readFileSync(process.argv[1], "utf8"));
let prevented = 0;
const click = (extra) => link.on.click({ preventDefault() { prevented++; }, button: 0, ...extra });
click({ ctrlKey: true });
const afterCtrl = calls.length + prevented;
click(); click();
setTimeout(() => console.log(JSON.stringify({ calls, afterCtrl, prevented, href: window.location.href })), 50);
"""


@pytest.mark.skipif(_NODE is None, reason="Node.js not available")
@pytest.mark.parametrize(("mode", "target"), [
    ("ok", "https://pay.test/s"), ("refused", "https://site.test/batch"),
    ("network", "https://site.test/batch"), ("badurl", "https://site.test/batch"),
])
def test_link_opens_stripe_or_falls_back_to_the_batch_page(mode, target):
    out = subprocess.run([_NODE, "-e", _HARNESS, str(STATIC / "checkout.js"), mode], capture_output=True, text=True,
                         encoding="utf-8", timeout=30, check=True)
    got = json.loads(out.stdout)
    assert got["href"] == target
    assert got["afterCtrl"] == 0 and got["prevented"] == 2  # ctrl+click is left to the browser
    assert got["calls"] == [["api/batch/checkout", {"locale": "fr", "src": "shopify_fr"}]]  # double click = one call
