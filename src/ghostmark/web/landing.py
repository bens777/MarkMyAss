"""Bilingual landing pages: real photos wrongly labeled as AI.

NOT LAUNCHED: every page is noindex, absent from the sitemap and llms.txt,
and linked from nowhere else on the site. To launch them: set ``INDEXABLE`` to
True and add their paths to ``INDEXABLE_PAGES`` in ``ghostmark.web.app``.

The texts live in ``content/landing/<key>.md``. Each key is also a purchase
source, and its path the page a customer who cancels returns to: see
``ghostmark.web.batch.CHECKOUT_SOURCES``.
"""

from __future__ import annotations

from ghostmark.web.batch import CHECKOUT_SOURCES
from ghostmark.web.content_render import (
    CONTENT_DIR,
    PageMeta,
    render_article_page,
    render_landing_markdown,
)

INDEXABLE = False


def _meta(key: str, title: str, description: str, crumb: str) -> PageMeta:
    topic, lang = key.split("_")
    path = CHECKOUT_SOURCES[key]
    english = CHECKOUT_SOURCES[f"{topic}_en"]
    return PageMeta(
        title=title,
        description=description,
        path=path,
        breadcrumbs=(("Accueil" if lang == "fr" else "Home", "/"), (crumb, path)),
        lang=lang,
        alternates=(("fr", CHECKOUT_SOURCES[f"{topic}_fr"]), ("en", english), ("x-default", english)),
        social_image="/static/markmyass-social-v3.jpg",
        indexable=INDEXABLE,
    )


LANDING_PAGE_META: dict[str, PageMeta] = {
    "instagram_fr": _meta(
        "instagram_fr",
        "Vraie photo étiquetée IA sur Instagram ? | MarkMyAss",
        "Instagram affiche une étiquette IA sur votre vraie photo ? Inspectez le fichier, nettoyez ses métadonnées et vérifiez le résultat. 1 essai gratuit par jour.",
        "Photo réelle étiquetée IA",
    ),
    "instagram_en": _meta(
        "instagram_en",
        "Real Photo Labeled AI on Instagram? | MarkMyAss",
        "Did Instagram put an AI label on your real photo? Inspect the file, clean its metadata and verify the result. 1 free clean per day, no account.",
        "Real photo labeled AI",
    ),
    "shopify_fr": _meta(
        "shopify_fr",
        "Photos produit Shopify étiquetées IA ? | MarkMyAss",
        "Votre vraie photo produit est étiquetée IA sur Instagram ou Facebook ? Vérifiez le fichier avant de publier. 1 nettoyage gratuit par jour, sans compte.",
        "Photos produit étiquetées IA",
    ),
    "shopify_en": _meta(
        "shopify_en",
        "Shopify Product Photos Labeled AI? | MarkMyAss",
        "Did Instagram or Facebook put an AI label on your real product photo? Check the file before you post. 1 free clean per day, no account needed.",
        "Product photos labeled AI",
    ),
}


def _language_links(meta: PageMeta) -> str:
    links = []
    for code, path in meta.alternates[:2]:
        current = ' active" aria-current="page' if code == meta.lang else ""
        links.append(f'<a class="lang-option{current}" href="{path.lstrip("/")}" lang="{code}" hreflang="{code}">{code.upper()}</a>')
    label = "Langue" if meta.lang == "fr" else "Language"
    return f'<nav class="lang-switch" aria-label="{label}">' + '<span class="lang-sep" aria-hidden="true">|</span>'.join(links) + "</nav>"


def render_landing_pages(*, base_path: str, public_url: str, nav_html: str) -> dict[str, str]:
    """path -> full HTML. ``nav_html`` is the header shared by all article pages."""

    return {
        meta.path: render_article_page(
            meta=meta,
            body_html=render_landing_markdown((CONTENT_DIR / "landing" / f"{key}.md").read_text(encoding="utf-8")),
            base_path=base_path,
            public_url=public_url,
            nav_html=nav_html.replace("</header>", _language_links(meta) + "</header>"),
            scripts=("static/checkout.js",),
        )
        for key, meta in LANDING_PAGE_META.items()
    }
