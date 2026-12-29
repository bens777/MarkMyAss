"""/fr: the homepage in French from the server, with the same working tool."""

from __future__ import annotations

import json
import re
import shutil
import socket
import subprocess
import threading
import time
from html import unescape
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ghostmark.web.app import create_app
from ghostmark.web.config import WebConfig
from ghostmark.web.french_home import LASTMOD, load_dictionary, translate

STATIC = Path(__file__).resolve().parents[1] / "src" / "ghostmark" / "web" / "static"
SITE = "https://markmyass.test"
TITLE = "Supprimer les métadonnées IA d'une photo | MarkMyAss"
DESCRIPTION = (
    "Votre photo est étiquetée IA ? Inspectez le fichier, supprimez ses métadonnées IA et vérifiez le résultat. "
    "1 nettoyage gratuit par jour, sans compte."
)
H1 = "Supprimez les métadonnées IA de vos photos et fichiers"


def _config(**overrides) -> WebConfig:
    base = dict(
        mode="local", base_path="/", public_url=SITE, session_ttl_seconds=600, rate_limit_per_minute=5000,
        max_concurrent_jobs=4, processing_timeout_seconds=30, max_upload_mb=10,
    )
    return WebConfig(**{**base, **overrides})


@pytest.fixture(scope="module")
def client():
    with TestClient(create_app(_config())) as c:
        yield c


def _texts() -> dict[str, str]:
    return load_dictionary((STATIC / "i18n-fr.js").read_text(encoding="utf-8"))


def _visible(html: str) -> str:
    body = re.sub(r"<script.*?</script>|<!--.*?-->", "", html.split("<body>")[1], flags=re.S)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", body)))


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not available")
def test_the_server_reads_exactly_the_dictionary_the_browser_uses():
    code = f"process.stdout.write(JSON.stringify(require({json.dumps(str(STATIC / 'i18n-fr.js'))}).dict))"
    out = subprocess.run(["node", "-e", code], capture_output=True, encoding="utf-8", check=True).stdout
    assert _texts() == json.loads(out)


def test_translate_handles_nesting_and_refuses_a_missing_text():
    html = '<div data-i18n="a">x<div>y</div></div><img alt="z" data-i18n-attr="alt:b" />'
    assert translate(html, {"a": "<b>A</b>", "b": 'q"r'}) == '<div><b>A</b></div><img alt="q&quot;r" />'
    with pytest.raises(KeyError):
        translate(html, {"a": "A"})


def test_head_is_french_and_reciprocal_with_the_english_home(client):
    fr, en = client.get("/fr"), client.get("/")
    assert fr.status_code == 200 and '<html lang="fr"' in fr.text
    assert f"<title>{TITLE}</title>" in fr.text
    for name in ('name="description"', 'property="og:description"', 'name="twitter:description"'):
        assert f'<meta {name} content="{DESCRIPTION}" />' in fr.text
    assert f'property="og:title" content="{TITLE}"' in fr.text and f'property="og:url" content="{SITE}/fr"' in fr.text
    assert 'property="og:locale" content="fr_FR"' in fr.text and 'property="og:locale" content="en_US"' in en.text
    assert f'rel="canonical" href="{SITE}/fr"' in fr.text and f'rel="canonical" href="{SITE}"' in en.text
    expected = [("fr", f"{SITE}/fr"), ("en", SITE), ("x-default", SITE)]
    for page in (fr.text, en.text):
        assert re.findall(r'rel="alternate" hreflang="([\w-]+)" href="([^"]+)"', page) == expected


def test_home_is_unchanged_never_redirects_and_links_to_fr(client):
    for path in ("/", "/fr"):
        for language in ("fr-FR", "en-US"):
            assert client.get(path, headers={"accept-language": language}, follow_redirects=False).status_code == 200
    html = client.get("/").text
    assert '<a href="fr" lang="fr" hreflang="fr">Version française</a>' in html.split("<footer>")[1]
    assert html.count("data-lang-set=") == 2 and "data-locale" not in html
    assert "<title>Claude Watermark Remover &amp; AI Metadata Cleaner | MarkMyAss</title>" in html
    assert ">Claude Watermark Remover &amp; AI Provenance Cleaner</h1>" in html


def test_every_text_is_french_without_javascript(client):
    fr, en = client.get("/fr").text, client.get("/").text
    assert re.findall(r"<h1[^>]*>(.*?)</h1>", fr) == [H1]
    assert "data-i18n" not in fr and "{{" not in fr
    visible, texts = _visible(fr), _texts()
    texts["hero.h1"] = texts["fr.h1"]
    for key, english in re.findall(r'data-i18n="([\w.]+)">([^<]{12,})<', en):
        french = _visible("<body>" + texts[key]).strip()
        assert french in visible, key
        if unescape(english).strip() != french:
            assert unescape(english).strip() not in visible, key
    for word in ("Switch to light mode", "Open navigation", "Skip to main"):
        assert word not in fr
    assert not re.search(r"(sans étiquette garanti|garanti[et]? sans étiquette|plus jamais (?:d')?étiquet)", visible, re.I)


@pytest.mark.parametrize("base_path", ["/", "/ghostmark/"])
def test_links_stay_in_french(base_path):
    with TestClient(create_app(_config(base_path=base_path))) as c:
        html = c.get("/fr").text
        assert f'<base href="{base_path}">' in html
        assert '<a href="fr" class="brand-link">' in html and 'href="fr#input-section"' in html
        assert not re.search(r'href="#[a-z]', html)  # would jump to the English page because of <base>
        assert re.findall(r'<a class="lang-option([^"]*)"[^>]*href="([^"]+)"', html) == [(" active", "fr"), ("", ".")]
        for href in set(re.findall(r'<a [^>]*href="([^"#:]+)["#]', html)) - {"batch"}:  # /batch: paid offer only
            assert c.get("/" + href.lstrip(".")).status_code == 200, href


def test_sitemap_and_llms_list_the_page(client):
    assert f"<loc>{SITE}/fr</loc><lastmod>{LASTMOD}</lastmod>" in client.get("/sitemap.xml").text
    assert f"{SITE}/fr -- " in client.get("/llms.txt").text


def test_pages_shared_by_both_languages_link_to_the_right_home():
    assert _texts()["nav.home.href"] == "fr" and "<a href='fr'>" in _texts()["batch.buy.freenote"]
    for name in ("batch.html", "legal.html", "privacy.html"):
        assert '<a href="." class="brand-link" data-i18n-attr="href:nav.home.href">' in (STATIC / name).read_text(encoding="utf-8")


# --- real browser: tool, quota, payment and return ---------------------------------------


class _FakeStripe:
    def __init__(self) -> None:
        self.sent: dict = {}

    def create_checkout_session(self, *, success_url, cancel_url, locale, src=None):
        self.sent = {"success": success_url, "cancel": cancel_url, "locale": locale}
        return "https://pay.test/session"

    def retrieve_session(self, session_id):
        return {
            "id": session_id, "mode": "payment", "payment_status": "paid", "amount_total": 199, "currency": "eur",
            "metadata": {"markmyass": "batch"}, "created": time.time() - 60,
        }


@pytest.fixture
def live(tmp_path):
    """(url, fake Stripe, browser): the hosted app on a free port."""

    sync_api = pytest.importorskip("playwright.sync_api")
    uvicorn = pytest.importorskip("uvicorn")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url, stripe = f"http://127.0.0.1:{port}", _FakeStripe()
    app = create_app(
        _config(
            mode="hosted", public_url=url, stats_db_path=str(tmp_path / "s.db"), batch_enabled=True,
            commerce_db_path=str(tmp_path / "c.db"), free_cleans_per_day=1, quota_secret="unit",
        ),
        batch_gateway=stripe,
    )
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        with sync_api.sync_playwright() as p:
            try:
                browser = p.chromium.launch()  # isolated, project-owned
            except sync_api.Error as exc:
                pytest.skip(f"Playwright Chromium unavailable: {exc}")
            while not server.started:
                time.sleep(0.05)
            yield url, stripe, browser
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_tool_quota_and_payment_from_fr(live):
    url, stripe, browser = live
    context = browser.new_context(locale="fr-FR")
    context.route("https://pay.test/**", lambda route: route.fulfill(body="stripe", content_type="text/html"))
    page = context.new_page()

    def clean_once():
        page.fill("#text-input", "bon\u200bjour")
        page.click("#btn-inspect")
        page.locator("#btn-clean").click()

    page.goto(f"{url}/fr")
    assert page.evaluate("document.documentElement.lang") == "fr" and page.title() == TITLE
    clean_once()
    page.wait_for_selector("#btn-verify:visible")
    assert page.url.split("#")[0] == f"{url}/fr"
    page.goto(f"{url}/fr")
    clean_once()
    pay = page.locator("#quota-modal a.btn.primary")
    assert pay.inner_text() == "Payer 1,99 € et continuer"
    with context.expect_page() as opened:
        pay.click()
    batch = opened.value
    batch.wait_for_selector("#btn-buy:visible")
    assert batch.locator("h1").inner_text().startswith("5 nettoyages pendant")
    batch.click("#btn-buy")
    batch.wait_for_url("https://pay.test/**")
    assert stripe.sent["locale"] == "fr" and stripe.sent["cancel"] == f"{url}/batch"
    batch.goto(stripe.sent["success"].replace("{CHECKOUT_SESSION_ID}", "cs_test_fr"))
    batch.wait_for_selector("#view-lot:not(.hidden)")
    assert "5 nettoyages restants" in batch.locator("#lot-status").inner_text()
    batch.click(".brand-link")
    batch.wait_for_url(f"{url}/fr")
    # Back on the first tab: the same text can now be cleaned with the paid lot.
    page.click("#quota-modal button")
    page.click("#btn-clean")
    page.wait_for_selector("#btn-verify:visible")
    assert "4 nettoyages restants" in page.locator("body").inner_text()


def _home(page) -> str:
    page.wait_for_function("() => !document.documentElement.hasAttribute('data-i18n-pending')")
    return "fr" if page.locator("#btn-inspect").inner_text() == "Inspecter" else "en"


@pytest.mark.parametrize(("locale", "own", "other"), [("fr-FR", "fr", "en-US"), ("en-US", "en", "fr-FR")])
def test_home_follows_the_browser_then_the_saved_choice(live, locale, own, other):
    url, _, browser = live
    page = browser.new_context(locale=locale).new_page()
    page.goto(url)
    assert _home(page) == own
    with page.expect_navigation():  # switches in place
        page.click(f"[data-lang-set='{other}']")
    assert page.url.rstrip("/") == url and _home(page) == other[:2]
    page.reload()
    assert _home(page) == other[:2]


@pytest.mark.parametrize("javascript", [True, False])
def test_fr_is_always_french_and_never_changes_the_saved_choice(live, javascript):
    url, _, browser = live
    page = browser.new_context(locale="en-US", java_script_enabled=javascript).new_page()
    page.goto(f"{url}/fr")
    assert page.locator("h1").inner_text() == H1 and page.title() == TITLE
    assert page.locator("html").get_attribute("lang") == "fr"
    if javascript:
        assert page.evaluate("localStorage.getItem('markmyass-language')") is None
        page.goto(url)
        assert _home(page) == "en"


def test_en_on_fr_remembers_english_and_opens_the_home(live):
    url, _, browser = live
    page = browser.new_context(locale="fr-FR").new_page()
    page.goto(f"{url}/fr")
    page.click("[data-lang-link='en-US']")
    page.wait_for_url(f"{url}/")
    assert _home(page) == "en"
    page.reload()
    assert _home(page) == "en"
    page.goto(f"{url}/fr")
    assert page.locator("h1").inner_text() == H1
