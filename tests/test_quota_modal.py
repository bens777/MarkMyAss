"""Free-quota popup: the 402 of /api/clean opens an accessible modal dialog.

Two layers: static wiring checks (always run), and a behavioural run of the real
static/app.js against a minimal fake DOM with Node (skipped if Node is missing).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "ghostmark" / "web" / "static"
HARNESS = Path(__file__).resolve().parent / "quota_modal_harness.js"
_NODE = shutil.which("node")


def test_static_wiring_modal_markup_and_css():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    for needle in ('"role", "dialog"', '"aria-modal", "true"', "aria-labelledby", "Escape", "closeQuotaDialog"):
        assert needle in js
    # All three 402 paths (file+text share doClean; reprocess too) open the dialog.
    assert js.count("showQuotaUsed(body)") >= 2
    # No inline-style attribute (CSP is style-src 'self'): styling is class based.
    assert 'setAttribute("style"' not in js
    for sel in (".modal-backdrop", ".modal-title", ".modal-actions", "body.modal-open"):
        assert sel in css
    assert "@media (max-width: 480px)" in css.split(".modal-backdrop", 1)[1]


def _run(locale: str, mode: str, variant: str = "free") -> dict:
    out = subprocess.run(
        [_NODE, str(HARNESS), str(STATIC / "app.js"), str(STATIC / "i18n.js"), locale, mode, variant],
        capture_output=True, text=True, encoding="utf-8", timeout=60, check=True, env={**os.environ, "TZ": "UTC"},
    )
    return json.loads(out.stdout.strip().splitlines()[-1])


PAY_FR = {"text": "Payer 1,99 € et continuer", "href": "https://example.test/batch", "target": "_blank", "rel": "noopener"}
PAY_EN = {**PAY_FR, "text": "Pay €1.99 and continue"}


@pytest.mark.skipif(_NODE is None, reason="Node.js not available")
@pytest.mark.parametrize("mode", ["text", "file"])
def test_modal_free_quota_used_french(mode):
    r = _run("fr-FR", mode)
    noun = "ce texte" if mode == "text" else "ce fichier"
    assert r["opened"] and r["role"] == "dialog" and r["ariaModal"] == "true"
    assert r["title"] == "Votre nettoyage gratuit du jour est utilisé"
    assert r["bodyText"] == (
        f"Pour continuer avec {noun} : 5 nettoyages pendant 24 h pour 1,99 €. "
        "Votre premier nettoyage du jour reste gratuit chaque jour."
    )
    assert r["pay"] == PAY_FR and r["closeText"] == "Fermer"
    _assert_behaviour(r)


@pytest.mark.skipif(_NODE is None, reason="Node.js not available")
def test_modal_free_quota_used_english():
    r = _run("en-US", "text")
    assert r["title"] == "Your free clean for today is used"
    assert r["bodyText"] == (
        "To continue with this text: 5 cleanings within 24 h for €1.99. Your first clean of the day stays free every day."
    )
    assert r["pay"] == PAY_EN and r["closeText"] == "Close"
    _assert_behaviour(r)


@pytest.mark.skipif(_NODE is None, reason="Node.js not available")
def test_modal_lot_exhausted_shows_remaining_and_deadline():
    fr = _run("fr-FR", "file", "exhausted")
    assert fr["title"] == "Votre lot de 5 nettoyages est utilisé"
    assert fr["bodyText"] == (
        "0 nettoyage restant, valable jusqu'à 13:00. "
        "Pour continuer avec ce fichier : 5 nettoyages pendant 24 h pour 1,99 €."
    )
    assert fr["pay"] == PAY_FR
    en = _run("en-US", "text", "exhausted")
    assert en["title"] == "Your lot of 5 cleanings is used up"
    assert en["bodyText"] == (
        "0 cleanings left, valid until 13:00. To continue with this text: 5 cleanings within 24 h for €1.99."
    )
    _assert_behaviour(fr)
    _assert_behaviour(en)


@pytest.mark.skipif(_NODE is None, reason="Node.js not available")
def test_modal_lot_expired():
    fr = _run("fr-FR", "text", "expired")
    assert fr["title"] == "Votre lot de 5 nettoyages a expiré"
    assert fr["bodyText"] == "Il s'est terminé à 08:00. Pour continuer avec ce texte : 5 nettoyages pendant 24 h pour 1,99 €."
    en = _run("en-US", "file", "expired")
    assert en["title"] == "Your lot of 5 cleanings has expired"
    assert en["bodyText"] == "It ended at 08:00. To continue with this file: 5 cleanings within 24 h for €1.99."
    _assert_behaviour(fr)
    _assert_behaviour(en)


@pytest.mark.skipif(_NODE is None, reason="Node.js not available")
def test_time_and_remaining_helpers():
    script = (
        "const m=require(process.argv[1]);const now=Date.UTC(2026,11,21,10,0,0);"
        "const at=(h)=>now/1000+h*3600;"
        "console.log(JSON.stringify(["
        "m.formatUntil(at(3),'fr-FR',now), m.formatUntil(at(20),'fr-FR',now), m.formatUntil(at(20),'en-US',now),"
        "m.formatUntil(at(60),'en-US',now),"
        "m.lotStatusText(3,at(3),'fr-FR',now), m.lotStatusText(1,at(3),'fr-FR',now), m.lotStatusText(0,at(3),'fr-FR',now),"
        "m.lotStatusText(1,at(3),'en-US',now), m.lotStatusText(4,at(20),'en-US',now)]));"
    )
    out = subprocess.run([_NODE, "-e", script, str(STATIC / "i18n.js")], capture_output=True, text=True, encoding="utf-8", timeout=30,
                         check=True, env={**os.environ, "TZ": "UTC"})
    got = json.loads(out.stdout.strip())
    assert got[0] == "13:00" and got[1] == "06:00 (demain)" and got[2] == "06:00 (tomorrow)"
    assert got[3] == "Wed 23 Dec 22:00"  # two days out: short date + time
    assert got[4] == "3 nettoyages restants, valables jusqu'à 13:00"
    assert got[5] == "1 nettoyage restant, valable jusqu'à 13:00"
    assert got[6] == "0 nettoyage restant, valable jusqu'à 13:00"
    assert got[7] == "1 cleaning left, valid until 13:00"
    assert got[8] == "4 cleanings left, valid until 06:00 (tomorrow)"


def _assert_behaviour(r: dict) -> None:
    assert r["focusOnPay"] and r["bodyLocked"]
    # The user's text stays in place and no inline error replaces the popup.
    assert r["userInputKept"] and r["inlineErrorUntouched"]
    # Focus trap.
    assert r["tabWrapsToPay"] and r["shiftTabWrapsToClose"] and r["tabFromOutsideComesIn"]
    # Closing: backdrop (not inner clicks), Escape, button; focus goes back, scroll unlocked.
    assert r["openAfterInnerClick"] and r["closedByBackdrop"]
    assert r["focusRestored"] and r["bodyUnlocked"]
    assert r["reopened"] and r["closedByEscape"] and r["closedByButton"]
    assert r["noStacking"]
