"""JSON-LD structured data for GhostMark's public pages.

Only implements schema.org types that are actually live, supported rich
result types in Google Search as of this writing, and only with fields
GhostMark can back up:

  - ``SoftwareApplication`` -- valid without ``aggregateRating``/``review``
    (Google's rich-result eligibility requires one of those, but omitting
    them just means no rich result, not invalid markup). GhostMark has no
    real review corpus, so it never fabricates one -- see CONTRIBUTING.md
    and the project's general "no invented numbers" rule.
  - ``WebSite`` -- name + url only. No ``SearchAction``/sitelinks
    searchbox markup: Google discontinued that feature (Nov 2024) and it
    would be dead weight.
  - ``BreadcrumbList`` -- for pages one or more levels below the homepage.

Deliberately NOT implemented: ``FAQPage``. Google removed FAQ rich
results from Search entirely in 2026 (not just restricted them to
government/health sites as in the 2023 policy) -- implementing the
markup would have zero SEO effect, so it isn't worth the maintenance
surface. FAQ-style content on GhostMark's pages is still useful to
readers; it's just plain HTML, not JSON-LD.
"""

from __future__ import annotations

import json
from typing import Any

SITE_NAME = "MarkMyAss"
GITHUB_URL = "https://github.com/bens777/MarkMyAss"

_APPLICATION_DESCRIPTION = (
    "Open-source tool to inspect, remove, and independently verify "
    "supported AI metadata, hidden Unicode, and C2PA provenance signals "
    "in text, PDFs, and images."
)


_APPLICATION_DESCRIPTION_FR = (
    "Outil open source pour inspecter, supprimer et vérifier de façon indépendante "
    "les métadonnées IA, l'Unicode caché et les signaux de provenance C2PA pris en "
    "charge dans les textes, les PDF et les images."
)


def _offers_fr(offers: Any, free_per_day: int, max_files: int) -> Any:
    if not isinstance(offers, list):
        return offers
    texts = (
        ("Version en ligne gratuite", f"{free_per_day} nettoyage gratuit par jour et par navigateur (fichiers et texte collé)."),
        (f"{max_files} nettoyages pendant 24 heures", f"{max_files} nettoyages (fichiers ou texte collé) valables 24 heures, en un seul paiement."),
        ("CLI, interface locale et Skill open source", "Gratuit et open source (MIT) ; fonctionne sur votre ordinateur, sans limite quotidienne."),
    )
    return [{**offer, "name": name, "description": text} for offer, (name, text) in zip(offers, texts, strict=True)]


def _offers(base: str, free_per_day: int, price_cents: int | None, max_files: int) -> tuple[bool, Any]:
    """(isAccessibleForFree, offers). With a daily free limit the hosted tool is
    NOT simply free: a limited free offer + a paid batch offer + the free
    open-source local tools. Without a limit everything is free."""

    if free_per_day <= 0 or price_cents is None:
        return True, {"@type": "Offer", "price": "0", "priceCurrency": "USD"}
    return False, [
        {
            "@type": "Offer",
            "name": "Hosted free tier",
            "description": f"{free_per_day} free clean per day per browser (files and pasted text).",
            "price": "0",
            "priceCurrency": "EUR",
        },
        {
            "@type": "Offer",
            "name": f"{max_files} cleanings for 24 hours",
            "description": f"{max_files} cleanings (files or pasted text) valid for 24 hours, for a single payment.",
            "price": f"{price_cents / 100:.2f}",
            "priceCurrency": "EUR",
            "url": f"{base}/batch",
        },
        {
            "@type": "Offer",
            "name": "Open-source CLI, local web UI and Skill",
            "description": "Free and open source (MIT); runs on your own machine, no daily limit.",
            "price": "0",
            "priceCurrency": "EUR",
        },
    ]


def software_application_jsonld(
    public_url: str, *, free_per_day: int = 0, batch_price_cents: int | None = None, batch_max_files: int = 5, lang: str = "en"
) -> dict[str, Any]:
    """SoftwareApplication structured data. No aggregateRating/review --
    GhostMark has no real review corpus and will not invent one."""

    base = public_url.rstrip("/")
    free, offers = _offers(base, free_per_day, batch_price_cents, batch_max_files)
    if lang == "fr":
        offers = _offers_fr(offers, free_per_day, batch_max_files)
    return {
        "@context": "https://schema.org",
        "@type": "SoftwareApplication",
        "name": SITE_NAME,
        "url": base,
        "description": _APPLICATION_DESCRIPTION_FR if lang == "fr" else _APPLICATION_DESCRIPTION,
        "applicationCategory": "DeveloperApplication",
        "operatingSystem": "Web, Windows, macOS, Linux",
        "isAccessibleForFree": free,
        "offers": offers,
        "license": f"{GITHUB_URL}/blob/main/LICENSE",
        "sameAs": [GITHUB_URL],
    }


def website_jsonld(public_url: str) -> dict[str, Any]:
    base = public_url.rstrip("/")
    return {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": SITE_NAME,
        "url": base,
    }


def breadcrumb_jsonld(public_url: str, items: list[tuple[str, str]]) -> dict[str, Any]:
    """``items`` is an ordered list of ``(name, path)`` pairs starting with
    ("Home", "/"). ``path`` is appended to ``public_url`` to form each
    breadcrumb's absolute URL."""

    base = public_url.rstrip("/")
    element_list = []
    for index, (name, path) in enumerate(items, start=1):
        url = base if path in ("", "/") else base + "/" + path.strip("/")
        element_list.append(
            {
                "@type": "ListItem",
                "position": index,
                "name": name,
                "item": url,
            }
        )
    return {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": element_list,
    }


def jsonld_script_tag(data: dict[str, Any] | list[dict[str, Any]]) -> str:
    """Render one or more JSON-LD objects as a single ``<script>`` tag.

    Escapes ``<`` so a value containing ``</script>`` can never break out
    of the tag -- standard technique for embedding JSON inside HTML.
    """

    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    safe = raw.replace("<", "\\u003c")
    return f'<script type="application/ld+json">{safe}</script>'


def breadcrumb_nav_html(public_url: str, items: list[tuple[str, str]], *, label: str = "Breadcrumb") -> str:
    """Visible, crawlable breadcrumb trail matching ``breadcrumb_jsonld``.

    Links use base-href-relative paths (no leading slash) like every other
    internal link in GhostMark, per the site's reverse-proxy subpath
    convention -- see content_render.py / lab_data.py for the same rule.
    """

    parts = []
    for index, (name, path) in enumerate(items):
        is_last = index == len(items) - 1
        href = "." if path in ("", "/") else path.strip("/")
        if is_last:
            parts.append(f'<span aria-current="page">{name}</span>')
        else:
            parts.append(f'<a href="{href}">{name}</a>')
    trail = ' <span class="crumb-sep">/</span> '.join(parts)
    return f'<nav class="breadcrumbs" aria-label="{label}">{trail}</nav>'
