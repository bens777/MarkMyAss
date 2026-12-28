"""Homepage: new positioning copy, nav links, Explain/receipt UI scaffolding present."""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

from ghostmark.web.app import create_app
from ghostmark.web.config import WebConfig


def _config(**overrides) -> WebConfig:
    base = dict(
        mode="hosted",
        base_path="/ghostmark/",
        public_url="https://markmyass.com/ghostmark",
        session_ttl_seconds=720,
        rate_limit_per_minute=1000,
        max_concurrent_jobs=4,
        processing_timeout_seconds=30,
        max_upload_mb=20,
    )
    base.update(overrides)
    return WebConfig(**base)


def test_homepage_has_new_positioning_copy():
    client = TestClient(create_app(_config()))
    html = client.get("/").text
    assert "Proof, not promises." in html
    assert "shows exactly what it removed" in html
    assert '100% undetectable' in html  # inside the honesty-note disclaimer


def test_homepage_trust_bar_matches_spec():
    client = TestClient(create_app(_config()))
    html = client.get("/").text
    for item in ["1 free clean per day", "Open source", "No account", "Independent verification", "Download your cleaned file"]:
        assert item in html


def test_homepage_links_to_lab_and_benchmarks_and_run_local():
    client = TestClient(create_app(_config()))
    html = client.get("/").text
    assert 'href="lab"' in html
    assert 'href="benchmarks"' in html
    assert 'href="run-ai-locally"' in html


def test_homepage_pixacash_placements_present():
    client = TestClient(create_app(_config()))
    html = client.get("/").text
    assert "Selling items online? Try PixaCash" in html          # homepage section + card
    assert "PixaCash estimates the resale value of an item from a single photo." in html
    assert "Try PixaCash →" in html                              # buttons
    assert "Open source · 1 free clean per day" in html          # credit line (banner + footer)
    # PixaCash is a recommendation, never the author/publisher of MarkMyAss.
    for banned in ("built by", "A free tool by", "team behind", "An open-source project by", "what else PixaCash builds"):
        assert banned not in html, banned
    assert "crew-tagline" not in html
    # Value first, PixaCash second: the post-verify card starts hidden
    # and is only revealed after the user has their verified result.
    assert 'id="pixacash-cta" class="pixacash-cta hidden"' in html


def test_homepage_pixacash_links_point_to_pixacash_com():
    """Every PixaCash link must point to the real pixacash.com domain
    (never a lookalike/typo domain), without tracking params."""

    client = TestClient(create_app(_config()))
    html = client.get("/").text
    links = re.findall(r'href="(https://pixacash[^"]*)"', html)
    # navbar + post-verify card + homepage section button
    assert len(links) == 3
    assert set(links) == {"https://pixacash.com"}


def test_magicconnect_is_a_single_discreet_footer_link_only():
    """MagicConnect is a secondary ecosystem link: exactly one footer
    occurrence, tracked URL, no button/CTA treatment, and PixaCash
    stays the primary acquisition path (strictly more placements)."""

    client = TestClient(create_app(_config()))
    html = client.get("/").text
    links = re.findall(r'href="(https://magicconnect\.ai/[^"]*)"', html)
    assert links == [
        "https://magicconnect.ai/?utm_source=markmyass&amp;utm_medium=footer&amp;utm_campaign=ecosystem"
    ]
    footer = html.split("<footer>", 1)[1]
    assert "magicconnect.ai" in footer  # in the footer...
    assert "magicconnect" not in html.split("<footer>", 1)[0].lower()  # ...and ONLY there
    # No CTA styling: the link is a plain footer-ecosystem line, not a button.
    assert re.search(r'class="btn[^"]*"[^>]*href="https://magicconnect', html) is None
    assert 'class="footer-ecosystem"' in footer
    pixacash_count = len(re.findall(r'href="https://pixacash\.com"', html))
    assert pixacash_count > len(links)


def test_homepage_footer_has_discord_join_the_crew_cta():
    client = TestClient(create_app(_config()))
    html = client.get("/").text
    # Exactly one Discord invite in the CTA.
    assert html.count("https://discord.gg/PnQGFKWMA") == 1
    # Exact copy, aria-label, and image alt.
    assert "Join the crew →" in html
    assert 'aria-label="Join the MarkMyAss Discord community"' in html
    assert 'alt="Pirate looking through a spyglass"' in html
    assert 'class="discord-footer-cta"' in html
    # The CTA lives inside the <footer>, as the footer's content.
    footer = html.split("<footer>", 1)[1].split("</footer>", 1)[0]
    assert "https://discord.gg/PnQGFKWMA" in footer
    assert "discord-footer-cta" in footer
    # Not duplicated anywhere else on the page (single CTA).
    assert html.count('class="discord-footer-cta"') == 1


def test_homepage_never_calls_pixacash_promo_a_popup_or_interstitial():
    """Sanity check the promo stays inline copy, not a modal/popup pattern."""

    client = TestClient(create_app(_config()))
    html = client.get("/").text
    assert "modal" not in html.lower()
    assert "popup" not in html.lower()
    assert "countdown" not in html.lower()


def test_homepage_has_explain_panel_scaffolding():
    client = TestClient(create_app(_config()))
    html = client.get("/").text
    assert 'id="explain-panel"' in html
    assert 'id="explain-list"' in html
    assert "What this means" in html


def test_homepage_has_receipt_download_scaffolding():
    client = TestClient(create_app(_config()))
    html = client.get("/").text
    assert 'id="receipt-downloads"' in html
    assert 'id="receipt-json"' in html
    assert 'id="receipt-html"' in html
    assert 'id="receipt-txt"' in html
    assert "Verification Receipt" in html


def test_homepage_statistical_watermark_note_links_to_lab():
    client = TestClient(create_app(_config()))
    html = client.get("/").text
    assert 'href="lab/claude-watermark"' in html


def test_app_js_defines_explanations_for_every_metadata_detector():
    from pathlib import Path

    app_js = (Path(__file__).parent.parent / "src" / "ghostmark" / "web" / "static" / "app.js").read_text(
        encoding="utf-8"
    )
    for detector in ["unicode", "exif", "xmp", "iptc", "png_text", "pdf_info", "pdf_xmp", "c2pa"]:
        assert f"{detector}:" in app_js, f"missing Explain copy for detector {detector!r}"


def test_app_js_wires_verdict_states_including_new_ones():
    from pathlib import Path

    app_js = (Path(__file__).parent.parent / "src" / "ghostmark" / "web" / "static" / "app.js").read_text(
        encoding="utf-8"
    )
    for verdict in ["verified_clean", "partial", "unverified", "not_applicable", "failed"]:
        assert verdict in app_js
