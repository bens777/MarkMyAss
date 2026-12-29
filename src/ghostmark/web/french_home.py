"""/fr: the homepage, already in French in the HTML the server sends.

Single source: the texts come from ``static/i18n-fr.js`` (the dictionary the
browser uses to translate "/") and the structure from ``static/index.html``.
This module only merges the two, at startup. "/" itself is unchanged: it still
follows the browser language and the visitor's saved choice.
"""

from __future__ import annotations

import json
import re
from html import escape

PATH = "/fr"
LASTMOD = "2026-12-29"  # sitemap date: update it when the page changes

_ENTRY = re.compile(r'^\s*"([\w.]+)":\s*("(?:[^"\\]|\\.)*"),?\s*$', re.M)
_MARKED = re.compile(r'<(\w+)\b[^>]*?\sdata-i18n="([\w.]+)"[^>]*>')
_MARKED_ATTR = re.compile(r'<\w+\b[^>]*?\sdata-i18n-attr="([^"]+)"[^>]*>')


def load_dictionary(js_source: str) -> dict[str, str]:
    """The ``dict`` object of i18n-fr.js (one ``"key": "text",`` per line)."""

    block = js_source.split("var dict = {", 1)[1].split("\n  };", 1)[0]
    return {key: json.loads(value) for key, value in _ENTRY.findall(block)}


def _end_of_content(html: str, tag: str, start: int) -> int:
    """Index of the closing tag matching a ``tag`` whose content starts at ``start``."""

    depth = 1
    for match in re.compile(rf"<(/?){tag}\b[^>]*>").finditer(html, start):
        depth += -1 if match.group(1) else 1
        if depth == 0:
            return match.start()
    raise ValueError(f"<{tag}> is never closed")


def _attribute(text: str) -> str:
    return escape(text, quote=False).replace('"', "&quot;")


def _translate_attributes(tag: str, spec: str, texts: dict[str, str]) -> str:
    for pair in spec.split(";"):
        name, key = (part.strip() for part in pair.split(":"))
        current = re.search(rf'(?<=\s){name}="[^"]*"', tag)
        if current is None:
            raise ValueError(f"attribute {name} is missing: {tag}")
        tag = f'{tag[: current.start()]}{name}="{_attribute(texts[key])}"{tag[current.end() :]}'
    return tag


def translate(html: str, texts: dict[str, str]) -> str:
    """Do once, on the server, what i18n-apply.js does in the browser.

    The markers are removed: nothing is left for the browser to translate. A
    missing text raises KeyError rather than serving a half-English page.
    """

    html = _MARKED_ATTR.sub(lambda m: _translate_attributes(m.group(0), m.group(1), texts), html)
    out, position = [], 0
    while match := _MARKED.search(html, position):
        out += [html[position : match.end()], texts[match.group(2)]]
        position = _end_of_content(html, match.group(1), match.end())
    out.append(html[position:])
    return re.sub(r'\sdata-i18n(?:-attr)?="[^"]*"', "", "".join(out))


def _swap(html: str, old: str, new: str) -> str:
    if html.count(old) != 1:
        raise ValueError(f"expected exactly once in index.html: {old}")
    return html.replace(old, new)


def french_home_template(index_html: str, js_source: str) -> str:
    """index.html -> its French version, placeholders ({{...}}) left in place."""

    texts = load_dictionary(js_source)
    texts["hero.h1"] = texts["fr.h1"]
    html = translate(index_html, texts)
    title = escape(texts["fr.title"], quote=False)
    html = re.sub(r"<title>.*?</title>", lambda _: f"<title>{title}</title>", html, count=1)
    for name, content in (
        ('name="description"', texts["fr.description"]),
        ('property="og:title"', texts["fr.title"]),
        ('property="og:description"', texts["fr.description"]),
        ('property="og:url"', "{{PUBLIC_URL}}" + PATH),
        ('property="og:locale"', "fr_FR"),
        ('property="og:locale:alternate"', "en_US"),
        ('property="og:image:alt"', texts["fr.image.alt"]),
        ('name="twitter:title"', texts["fr.title"]),
        ('name="twitter:description"', texts["fr.description"]),
        ('name="twitter:image:alt"', texts["fr.image.alt"]),
    ):
        old = re.search(rf'<meta {name} content="[^"]*" />', html)
        if old is None:
            raise ValueError(f"missing in index.html: {name}")
        html = _swap(html, old.group(0), f'<meta {name} content="{_attribute(content)}" />')
    path = PATH.lstrip("/")
    for old_text, new_text in (
        ('<html lang="en-US">', '<html lang="fr" data-locale="fr-FR">'),
        ('<link rel="canonical" href="{{PUBLIC_URL}}" />', '<link rel="canonical" href="{{PUBLIC_URL}}' + PATH + '" />'),
        ('<a href="." class="brand-link">', f'<a href="{path}" class="brand-link">'),
        # Real links here: EN remembers English (i18n-apply.js), then opens "/".
        (
            '<button type="button" class="lang-option" data-lang-set="fr-FR" lang="fr">FR</button>',
            f'<a class="lang-option active" aria-current="page" href="{path}" lang="fr" hreflang="fr" data-lang-link="fr-FR">FR</a>',
        ),
        (
            '<button type="button" class="lang-option" data-lang-set="en-US" lang="en">EN</button>',
            '<a class="lang-option" href="." lang="en" hreflang="en" data-lang-link="en-US">EN</a>',
        ),
    ):
        html = _swap(html, old_text, new_text)
    # With <base>, a bare "#anchor" would leave /fr for the English homepage.
    return re.sub(r'href="#(?=[a-z])', f'href="{path}#', html)
