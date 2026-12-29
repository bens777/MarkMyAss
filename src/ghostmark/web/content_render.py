"""Renders long-form Markdown content pages (e.g. /run-local) into full HTML pages.

Keeps content (a plain Markdown file, easy for a future contributor to
edit without touching Python) separate from rendering logic and from the
app's own vanilla-JS single-page cleaner UI. Page metadata (title,
description, canonical path) is passed in by the route rather than
parsed out of the Markdown file, since there's currently exactly one
page and a bespoke frontmatter parser would be more machinery than the
problem needs.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import markdown as _markdown

from ghostmark.web.seo import breadcrumb_jsonld, breadcrumb_nav_html, jsonld_script_tag
from ghostmark.web.static_versions import version_assets

CONTENT_DIR = Path(__file__).parent / "content"

_MARKDOWN_EXTENSIONS = ["tables", "fenced_code", "sane_lists", "toc"]
_MARKDOWN_EXTENSION_CONFIG = {"toc": {"permalink": "#", "baselevel": 1}}


@dataclass(frozen=True)
class PageMeta:
    title: str
    description: str
    path: str  # e.g. "/run-local" -- appended to the deployment's public_url for canonical/OG
    # Ordered (name, path) pairs for BreadcrumbList + the visible breadcrumb
    # trail, starting with ("Home", "/"). None on pages that don't need one
    # (e.g. the homepage itself).
    breadcrumbs: tuple[tuple[str, str], ...] | None = None
    lang: str = "en"  # "en" | "fr": <html lang> and the page shell's own texts
    # (hreflang, path) of every language version, this page included.
    alternates: tuple[tuple[str, str], ...] = ()
    social_image: str | None = None  # e.g. "/static/card.jpg" (1200x630)
    indexable: bool = True


_FOOTER_FR = (
    '<p>MarkMyAss est open source (MIT), propulsé par le moteur GhostMark. '
    '<a href="https://github.com/bens777/MarkMyAss" rel="noopener">Code source sur GitHub</a>.</p>'
    '<p>Open source · 1 nettoyage gratuit par jour</p>'
    '<p class="footer-ecosystem"><a href="https://magicconnect.ai/?utm_source=markmyass'
    '&amp;utm_medium=footer&amp;utm_campaign=ecosystem" rel="noopener">MagicConnect.ai</a>'
    ' — les conversations clients IA, automatisées.</p>'
    '<nav class="footer-sitemap" aria-label="Plus de pages MarkMyAss">'
    '<a href="fr/photo-reelle-etiquetee-ia-instagram">Vraie photo étiquetée IA sur Instagram</a>'
    '<a href="fr/photos-produit-shopify-etiquette-ia">Photos produit Shopify étiquetées IA</a>'
    '</nav>'
    '<nav class="footer-sitemap footer-legal" aria-label="Pages légales">'
    '<a href="legal">Mentions légales &amp; CGV</a><a href="privacy">Confidentialité</a></nav>'
)


def _language_and_social_tags(meta: PageMeta, public_url: str) -> str:
    base = public_url.rstrip("/")
    tags = [f'<link rel="alternate" hreflang="{code}" href="{base}{path}" />' for code, path in meta.alternates]
    if meta.alternates:
        locales = {"en": "en_US", "fr": "fr_FR"}
        tags.append(f'<meta property="og:locale" content="{locales[meta.lang]}" />')
        tags += [
            f'<meta property="og:locale:alternate" content="{locales[code]}" />'
            for code, _ in meta.alternates
            if code in locales and code != meta.lang
        ]
    if meta.social_image:
        tags += [
            f'<meta property="og:image" content="{base}{meta.social_image}" />',
            '<meta property="og:image:width" content="1200" />',
            '<meta property="og:image:height" content="630" />',
            f'<meta name="twitter:image" content="{base}{meta.social_image}" />',
        ]
    return "".join(f"\n  {tag}" for tag in tags)


def render_landing_markdown(markdown_text: str) -> str:
    """Like render_markdown_to_html, plus ``{.btn .primary}`` attributes on links
    and without heading permalinks (their ``#id`` would resolve against <base>)."""

    return _markdown.markdown(
        markdown_text,
        extensions=["tables", "sane_lists", "toc", "attr_list"],
        extension_configs={"toc": {"permalink": False}},
        output_format="html5",
    )


def render_markdown_to_html(markdown_text: str) -> str:
    return _markdown.markdown(
        markdown_text,
        extensions=_MARKDOWN_EXTENSIONS,
        extension_configs=_MARKDOWN_EXTENSION_CONFIG,
        output_format="html5",
    )


def inject_context(markdown_text: str, context: dict[str, str]) -> str:
    """Substitute ``{{KEY}}`` placeholders in a Markdown source with generated content.

    Deliberately simple string substitution, not a templating engine --
    used to splice generated content (e.g. the Lab's capability table,
    itself generated from ``ghostmark.web.lab_data`` so it can never say
    something the code doesn't back up) into otherwise-static, hand-edited
    Markdown prose.
    """

    for key, value in context.items():
        markdown_text = markdown_text.replace("{{" + key + "}}", value)
    return markdown_text


def render_article_page(
    *,
    meta: PageMeta,
    body_html: str,
    base_path: str,
    public_url: str,
    nav_html: str,
    structured_data: list[dict] | None = None,
    footer_html: str | None = None,
    scripts: tuple[str, ...] = (),
) -> str:
    """Wrap rendered article HTML in a full page shell matching GhostMark's site chrome."""

    canonical_url = public_url.rstrip("/") + meta.path

    jsonld_blocks = list(structured_data or [])
    breadcrumb_html = ""
    if meta.breadcrumbs:
        jsonld_blocks.append(breadcrumb_jsonld(public_url, list(meta.breadcrumbs)))
        breadcrumb_html = breadcrumb_nav_html(
            public_url, list(meta.breadcrumbs), label="Fil d'Ariane" if meta.lang == "fr" else "Breadcrumb"
        )

    jsonld_html = "\n  ".join(jsonld_script_tag(block) for block in jsonld_blocks)

    if footer_html is None and meta.lang == "fr":
        footer_html = _FOOTER_FR
    skip_text = "Aller au contenu principal" if meta.lang == "fr" else "Skip to main content"
    # A bare "#main-content" would resolve against <base>, i.e. the homepage.
    skip_href = f"{meta.path.lstrip('/')}#main-content" if meta.alternates else "#main-content"
    scripts_html = "".join(f'\n  <script src="{src}"></script>' for src in scripts)

    footer = footer_html if footer_html is not None else (
        '<p>MarkMyAss is open source (MIT), powered by the GhostMark engine. '
        '<a href="https://github.com/bens777/MarkMyAss" rel="noopener">Source on GitHub</a>.</p>'
        '<p>Open source · 1 free clean per day</p>'
        '<p class="footer-ecosystem"><a href="https://magicconnect.ai/?utm_source=markmyass'
        '&amp;utm_medium=footer&amp;utm_campaign=ecosystem" rel="noopener">MagicConnect.ai</a>'
        ' — AI customer conversations, automated.</p>'
        '<nav class="footer-sitemap" aria-label="More MarkMyAss pages">'
        '<a href="real-photo-labeled-ai-instagram">Real Photo Labeled AI on Instagram</a>'
        '<a href="shopify-product-photos-ai-label">Shopify Product Photos Labeled AI</a>'
        '</nav>'
        # Legal notice / terms of sale and privacy policy, on every page.
        # These article pages are English-only, hence the English labels.
        '<nav class="footer-sitemap footer-legal" aria-label="Legal pages">'
        '<a href="legal">Legal &amp; Terms</a><a href="privacy">Privacy</a></nav>'
    )

    return version_assets(f"""<!doctype html>
<html lang="{meta.lang}">
<head>
  <base href="{base_path}">
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{meta.title}</title>
  <meta name="description" content="{meta.description}" />
  <meta name="robots" content="{"index, follow" if meta.indexable else "noindex"}" />
  <link rel="canonical" href="{canonical_url}" />

  <meta property="og:type" content="article" />
  <meta property="og:title" content="{meta.title}" />
  <meta property="og:description" content="{meta.description}" />
  <meta property="og:url" content="{canonical_url}" />
  <meta property="og:site_name" content="MarkMyAss" />
  <meta name="twitter:card" content="{"summary_large_image" if meta.social_image else "summary"}" />
  <meta name="twitter:title" content="{meta.title}" />
  <meta name="twitter:description" content="{meta.description}" />{_language_and_social_tags(meta, public_url)}

  <link rel="icon" href="static/favicon.ico" sizes="48x48" />
  <link rel="icon" type="image/png" href="static/art/markmyass-logo-64.png" sizes="64x64" />
  <link rel="apple-touch-icon" href="static/art/markmyass-logo-180.png" />

  <script src="static/theme-init.js"></script>
  <link rel="stylesheet" href="static/style.css" />
  <link rel="stylesheet" href="static/article.css" />
  {jsonld_html}
</head>
<body>
  <a href="{skip_href}" class="skip-link">{skip_text}</a>
  <main class="wrap article-wrap" id="main-content">
    {nav_html}
    {breadcrumb_html}
    <article class="article">
{body_html}
    </article>
    <footer>
      {footer}
    </footer>
  </main>{scripts_html}
</body>
</html>
""")
