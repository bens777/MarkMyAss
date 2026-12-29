"""FastAPI application for GhostMark's web UI -- local desktop mode and the
public markmyass.com hosted deployment share this same app.

Design constraints enforced here:
  - No route ever proxies or fetches anything over the network -- with one
    opt-in exception: the paid batch lot (ghostmark.web.batch, off by
    default) talks to Stripe's API, and only when explicitly enabled.
  - Uploaded files are stored only in a per-session temp directory under the
    OS temp dir, with a randomized session id and a sanitized filename.
  - Sessions (and their temp files) are cleaned up after a TTL (10-15
    minutes, see WebConfig), on explicit delete, and on process exit --
    nothing lingers on disk. A session is intentionally NOT deleted the
    instant the cleaned file is downloaded, because the verification
    receipt is a separate, later download of the same session.
  - No CORS headers are ever added -- the frontend is same-origin only.
  - The caller (ghostmark.cli.ui, or the production Docker CMD) is
    responsible for choosing the bind address; this module never binds a
    socket itself. Local mode binds 127.0.0.1 only; the hosted deployment
    is only reachable through its reverse proxy (see DEPLOY.md).
"""

from __future__ import annotations

import atexit
import hashlib
import logging
import secrets
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from ghostmark import __version__
from ghostmark.cleaner import clean_file, clean_text_content
from ghostmark.independent_verify import C2paToolVerifier, ExifToolVerifier
from ghostmark.inspector import inspect_file, inspect_text
from ghostmark.models import CleanResult, VerifyResult
from ghostmark.receipt import VerificationReceipt, build_receipt
from ghostmark.reprocess import PROFILES, profiles_dict, reprocess_image_bytes
from ghostmark.robustness import build_robustness_report
from ghostmark.security import (
    MAX_TEXT_UPLOAD_BYTES,
    MAX_TEXT_UPLOAD_MB,
    TEXT_EXTENSIONS,
    TEXT_LIMIT_MESSAGE,
    FileTooLargeError,
    UnsupportedFileTypeError,
    check_supported,
    sanitize_filename,
    sniff_mime_matches_extension,
    suffix_of,
)
from ghostmark.verifier import verify_file, verify_text
from ghostmark.web import batch, french_home, lab_data
from ghostmark.web.benchmarks import run_benchmarks, to_markdown_table, to_summary_markdown
from ghostmark.web.concurrency import BoundedRunner, ProcessingTimeoutError, ServerBusyError
from ghostmark.web.config import WebConfig, load_config
from ghostmark.web.content_render import (
    CONTENT_DIR,
    PageMeta,
    inject_context,
    render_article_page,
    render_markdown_to_html,
)
from ghostmark.web.landing import LANDING_PAGE_META, render_landing_pages
from ghostmark.web.landing import LASTMOD as LANDING_LASTMOD
from ghostmark.web.quota import Decision, FreeQuota
from ghostmark.web.security_middleware import RateLimitMiddleware, SecurityHeadersMiddleware
from ghostmark.web.seo import jsonld_script_tag, software_application_jsonld, website_jsonld
from ghostmark.web.static_versions import version_assets
from ghostmark.web.stats import UsageStats

STATIC_DIR = Path(__file__).parent / "static"
TTL_SWEEP_INTERVAL_SECONDS = 60

SKILL_PAGE_META = PageMeta(
    title="MarkMyAss Skill — AI Watermark & Metadata Cleaner for Your AI Workflow",
    description=(
        "Install MarkMyAss in your AI workflow (Claude Code, claude.ai, Agent SDK) to inspect, "
        "clean and verify supported AI watermark, metadata and provenance signals automatically."
    ),
    path="/skill",
    breadcrumbs=(("Home", "/"), ("Skill", "/skill")),
)

RUN_LOCAL_PAGE_META = PageMeta(
    title="Run AI Models Locally — Avoid Provider-Side Provenance at the Source | MarkMyAss",
    description=(
        "A practical developer guide to running open-weight AI models locally or on rented "
        "GPUs. Compare models, hardware, budgets, and installation paths."
    ),
    path="/run-ai-locally",
    breadcrumbs=(("Home", "/"), ("Run AI Models Locally", "/run-ai-locally")),
)
_ARTICLE_NAV_HTML = (
    '<header class="article-header"><a href="." class="brand-link">'
    '<img src="static/art/markmyass-logo-64.png" alt="" width="22" height="22" '
    'style="vertical-align: -4px; margin-right: 0.35rem;" /> MarkMyAss</a></header>'
)

# AI Watermark Lab pages: "" is /lab itself, everything else is /lab/<slug>.
LAB_PAGE_META: dict[str, PageMeta] = {
    "": PageMeta(
        title="MarkMyAss AI Watermark Lab — Proof, Not Promises",
        description=(
            "A living, honest technical reference for AI watermark and provenance signals: "
            "what MarkMyAss can detect, remove, and independently verify -- and what it can't."
        ),
        path="/lab",
        breadcrumbs=(("Home", "/"), ("AI Watermark Lab", "/lab")),
    ),
    "claude-watermark": PageMeta(
        title='Lab: "Claude Watermark" — Metadata vs. Hidden Unicode vs. Statistical Watermarking | MarkMyAss',
        description=(
            "Three different things get called the 'Claude watermark.' This page separates "
            "file metadata, hidden Unicode, and statistical text watermarking -- and is honest "
            "about which of them can actually be tested today."
        ),
        path="/lab/claude-watermark",
        breadcrumbs=(("Home", "/"), ("AI Watermark Lab", "/lab"), ('"Claude Watermark"', "/lab/claude-watermark")),
    ),
    "c2pa": PageMeta(
        title="Lab: C2PA / Content Credentials — Detection, Removal, Limits | MarkMyAss",
        description="What MarkMyAss's C2PA support actually does: JUMBF container detection, "
        "not cryptographic manifest validation. Methodology, commands, and sources.",
        path="/lab/c2pa",
        breadcrumbs=(("Home", "/"), ("AI Watermark Lab", "/lab"), ("C2PA", "/lab/c2pa")),
    ),
    "hidden-unicode": PageMeta(
        title="Lab: Hidden Unicode — Detection & Removal Methodology | MarkMyAss",
        description="How MarkMyAss detects and safely removes hidden/invisible Unicode "
        "characters from text, and why load-bearing characters are preserved by default.",
        path="/lab/hidden-unicode",
        breadcrumbs=(("Home", "/"), ("AI Watermark Lab", "/lab"), ("Hidden Unicode", "/lab/hidden-unicode")),
    ),
    "pdf-metadata": PageMeta(
        title="Lab: PDF Metadata — DocInfo & XMP Detection and Removal | MarkMyAss",
        description="How MarkMyAss detects and removes PDF DocInfo and XMP metadata, "
        "independently verified with ExifTool, without altering page content.",
        path="/lab/pdf-metadata",
        breadcrumbs=(("Home", "/"), ("AI Watermark Lab", "/lab"), ("PDF Metadata", "/lab/pdf-metadata")),
    ),
}
_slug_to_key = {
    "claude-watermark": "claude_statistical_watermark",
    "c2pa": "c2pa",
    "hidden-unicode": "hidden_unicode",
    "pdf-metadata": "pdf_metadata",
}

BENCHMARKS_PAGE_META = PageMeta(
    title="MarkMyAss Benchmarks — Real Results From the Public Test Corpus",
    description="Detection, cleaning, and independent-verification pass rates generated by "
    "actually running MarkMyAss's reproducible test corpus -- not hand-typed numbers.",
    path="/benchmarks",
    breadcrumbs=(("Home", "/"), ("Benchmarks", "/benchmarks")),
)

# SEO landing pages: one distinct search intent each -- see CONTRIBUTING.md
# before adding another one (no doorway-page duplicates: swapping a
# provider name into an existing page's text is not a new page).
SEO_PAGE_META: dict[str, PageMeta] = {
    "claude-watermark-remover": PageMeta(
        title="Claude Watermark Remover — Inspect, Clean & Verify | MarkMyAss",
        description=(
            "Remove supported Claude-related signals -- hidden Unicode, file metadata, C2PA "
            "container -- and see exactly why the statistical text watermark isn't verifiable yet."
        ),
        path="/claude-watermark-remover",
        breadcrumbs=(("Home", "/"), ("Claude Watermark Remover", "/claude-watermark-remover")),
    ),
    "claude-watermark-detector": PageMeta(
        title="Claude Watermark Detector — What MarkMyAss Can Actually Check | MarkMyAss",
        description=(
            "What a 'Claude watermark' check can and can't prove: supported detection signals, "
            "what NOT FOUND means, and why no public statistical-watermark detector exists yet."
        ),
        path="/claude-watermark-detector",
        breadcrumbs=(("Home", "/"), ("Claude Watermark Detector", "/claude-watermark-detector")),
    ),
    "ai-watermark-remover": PageMeta(
        title="AI Watermark Remover — Every Mechanism, Explained Separately | MarkMyAss",
        description=(
            "AI watermark means at least five different mechanisms. See MarkMyAss's real support "
            "matrix for hidden Unicode, metadata, C2PA, and statistical text watermarks."
        ),
        path="/ai-watermark-remover",
        breadcrumbs=(("Home", "/"), ("AI Watermark Remover", "/ai-watermark-remover")),
    ),
    "ai-metadata-cleaner": PageMeta(
        title="AI Metadata Cleaner — PDF, JPEG, PNG, WebP | MarkMyAss",
        description=(
            "Remove EXIF, XMP, IPTC, and PDF DocInfo metadata at the byte/segment level -- no "
            "re-encoding -- independently verified with ExifTool."
        ),
        path="/ai-metadata-cleaner",
        breadcrumbs=(("Home", "/"), ("AI Metadata Cleaner", "/ai-metadata-cleaner")),
    ),
    "c2pa-remover": PageMeta(
        title="C2PA Remover — Detection, Removal & Limitations | MarkMyAss",
        description=(
            "What MarkMyAss actually sees and removes in a C2PA manifest's JUMBF container -- "
            "and why that isn't the same as cryptographic provenance validation."
        ),
        path="/c2pa-remover",
        breadcrumbs=(("Home", "/"), ("C2PA Remover", "/c2pa-remover")),
    ),
    "content-credentials-remover": PageMeta(
        title="Content Credentials Remover — The 'cr' Icon, Explained | MarkMyAss",
        description=(
            "What the Content Credentials icon means, how it relates to C2PA, and what MarkMyAss "
            "can and can't do about the manifest behind it."
        ),
        path="/content-credentials-remover",
        breadcrumbs=(("Home", "/"), ("Content Credentials Remover", "/content-credentials-remover")),
    ),
    "hidden-unicode-remover": PageMeta(
        title="Hidden Unicode Remover — Strip Invisible Characters From Text | MarkMyAss",
        description=(
            "Detect and remove zero-width spaces, Unicode Tags steganography, and other invisible "
            "characters from pasted text, without mangling legitimate content. Open source; "
            "1 free clean per day online."
        ),
        path="/hidden-unicode-remover",
        breadcrumbs=(("Home", "/"), ("Hidden Unicode Remover", "/hidden-unicode-remover")),
    ),
}

# Every publicly indexable page's canonical path, in priority order -- feeds
# both /sitemap.xml and (implicitly, by NOT including them) the /robots.txt
# disallow logic. Session/download/API routes are never listed here: they're
# per-visitor, ephemeral, and already blanket-disallowed in robots.txt.
INDEXABLE_PAGES: tuple[str, ...] = (
    "/",
    french_home.PATH,
    SKILL_PAGE_META.path,
    *(meta.path for meta in SEO_PAGE_META.values()),
    *(meta.path for meta in LAB_PAGE_META.values()),
    BENCHMARKS_PAGE_META.path,
    RUN_LOCAL_PAGE_META.path,
    *(meta.path for meta in LANDING_PAGE_META.values()),
)

log = logging.getLogger("ghostmark.web")


class _Session:
    def __init__(self, kind: str) -> None:
        self.kind = kind  # "text" | "file"
        self.workdir = Path(tempfile.mkdtemp(prefix="ghostmark-session-"))
        self.text: str | None = None
        self.cleaned_text: str | None = None
        self.original_path: Path | None = None
        self.cleaned_path: Path | None = None
        self.original_name: str = ""
        self.created_at = time.time()
        self.clean_result: CleanResult | None = None
        self.verify_result: VerifyResult | None = None
        # Reprocess (pixel-level) output for this session, if produced.
        self.reprocessed_path: Path | None = None
        self.reprocess_result: Any = None
        # Guards the usage counter so a session is counted at most once, no
        # matter how many times /api/clean is called for it (re-clean,
        # reload) -- see _count_clean in create_app.
        self.stats_counted = False
        # Free-quota credit: set once this session has been counted (or was
        # covered by a paid lot), so re-cleaning or reprocessing the same
        # session never consumes a second credit.
        self.quota_counted = False

    def is_expired(self, ttl_seconds: float) -> bool:
        return (time.time() - self.created_at) > ttl_seconds

    def cleanup(self) -> None:
        shutil.rmtree(self.workdir, ignore_errors=True)


class _SessionStore:
    def __init__(self, ttl_seconds: int) -> None:
        self._sessions: dict[str, _Session] = {}
        self._lock = threading.Lock()
        self.ttl_seconds = ttl_seconds

    def create(self, kind: str) -> tuple[str, _Session]:
        session_id = secrets.token_urlsafe(24)
        session = _Session(kind)
        with self._lock:
            self._sessions[session_id] = session
        return session_id, session

    def get(self, session_id: str) -> _Session:
        with self._lock:
            session = self._sessions.get(session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Unknown or expired session.")
        return session

    def drop(self, session_id: str) -> None:
        with self._lock:
            session = self._sessions.pop(session_id, None)
        if session is not None:
            session.cleanup()

    def sweep_expired(self) -> None:
        with self._lock:
            expired_ids = [sid for sid, s in self._sessions.items() if s.is_expired(self.ttl_seconds)]
            expired = [self._sessions.pop(sid) for sid in expired_ids]
        for session in expired:
            session.cleanup()

    def cleanup_all(self) -> None:
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for session in sessions:
            session.cleanup()


class TextIn(BaseModel):
    text: str


def _inject_base_href(html: str, base_path: str) -> str:
    """Rewrite the page so every relative link resolves correctly when served
    under a reverse-proxy subpath (see /ghostmark deployment), and version its
    CSS and JS addresses."""

    return version_assets(html).replace("<head>", f'<head>\n  <base href="{base_path}">', 1)


_UPLOAD_READ_CHUNK = 1024 * 1024  # 1 MB


async def _read_upload_bounded(file: UploadFile, max_bytes: int) -> bytes:
    """Read an upload in chunks, aborting as soon as it exceeds ``max_bytes``.

    Avoids buffering an arbitrarily large body into memory before the size
    check runs (a client can lie about or omit Content-Length).
    """

    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(_UPLOAD_READ_CHUNK)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise FileTooLargeError(f"Upload exceeds the {max_bytes / (1024 * 1024):.0f} MB limit.")
        chunks.append(chunk)
    return b"".join(chunks)


def create_app(config: WebConfig | None = None, *, batch_gateway: Any = None) -> FastAPI:
    # batch_gateway exists so tests can inject a fake Stripe client;
    # production leaves it None and builds the real one.
    config = config or load_config()

    # openapi_url=None also disables the raw schema at /openapi.json (docs
    # and redoc are already off); MarkMyAss has no need to publish its API
    # surface. Setting openapi_url to None makes docs_url/redoc_url moot too.
    app = FastAPI(
        title="GhostMark",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.config = config

    store = _SessionStore(ttl_seconds=config.session_ttl_seconds)
    app.state.store = store  # exposed for tests/introspection, not used by any route
    atexit.register(store.cleanup_all)

    # Durable, aggregate-only usage stats (homepage social proof). Default
    # path is a temp-dir file for local/dev; production points
    # GHOSTMARK_STATS_DB at a dedicated writable volume so the counter
    # survives restarts. Stores ONLY aggregate numbers -- never any file.
    stats_db_path = config.stats_db_path or str(Path(tempfile.gettempdir()) / "ghostmark-usage-stats.db")
    stats = UsageStats(stats_db_path)
    app.state.stats = stats

    runner = BoundedRunner(max_concurrent=config.max_concurrent_jobs, timeout_seconds=config.processing_timeout_seconds)
    app.state.runner = runner
    atexit.register(runner.shutdown)

    exif_verifier = ExifToolVerifier()
    c2patool_verifier = C2paToolVerifier()

    stop_sweeper = threading.Event()

    def _sweep_loop() -> None:
        while not stop_sweeper.wait(TTL_SWEEP_INTERVAL_SECONDS):
            store.sweep_expired()
            feature = getattr(app.state, "batch", None)
            if feature is not None:
                feature.sweep()

    sweeper_thread = threading.Thread(target=_sweep_loop, daemon=True, name="ghostmark-session-ttl-sweeper")
    sweeper_thread.start()
    atexit.register(stop_sweeper.set)

    # No CORS middleware is added intentionally: the frontend is served
    # same-origin by this app, so there is no legitimate cross-origin
    # caller and no Access-Control-Allow-Origin should ever be sent.
    app.add_middleware(
        RateLimitMiddleware,
        requests_per_minute=config.rate_limit_per_minute,
        exempt_prefixes=batch.RATE_LIMIT_EXEMPT_PREFIXES if config.batch_enabled else (),
    )
    app.add_middleware(SecurityHeadersMiddleware)

    @app.exception_handler(Exception)
    async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        # Never leak internals (paths, tracebacks) to the client.
        log.error("Unhandled error on %s %s: %s", request.method, request.url.path, exc.__class__.__name__)
        return JSONResponse({"detail": "An unexpected error occurred."}, status_code=500)

    _not_found_html = version_assets(f"""<!doctype html>
<html lang="en">
<head>
  <base href="{config.base_path}">
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Uncharted waters (404) | MarkMyAss</title>
  <meta name="robots" content="noindex" />
  <link rel="icon" href="static/favicon.ico" sizes="48x48" />
  <link rel="icon" type="image/png" href="static/art/markmyass-logo-64.png" sizes="64x64" />
  <link rel="stylesheet" href="static/style.css" />
  <link rel="stylesheet" href="static/article.css" />
</head>
<body>
  <main class="wrap article-wrap" id="main-content">
    {_ARTICLE_NAV_HTML}
    <article class="article" style="text-align: center;">
      <p class="article-hero">
        <img src="static/art/page-404.webp" alt="Illustration: a lost pirate in a rowboat holds up a lantern and an upside-down map while an equally lost ghost floats beside the boat, shrugging" width="440" height="295" class="hero-illustration" />
      </p>
      <p class="kicker">Uncharted waters.</p>
      <h1>404 — this page isn't on the map</h1>
      <p>The crew searched the whole ship: no page here, not even a ghost
      of one. Either the address has a typo, or this cargo was never
      aboard.</p>
      <p><a href="." class="btn primary">Back to the cleaner</a></p>
      <p><a href="lab">AI Watermark Lab</a> · <a href="benchmarks">Benchmarks</a> · <a href="run-ai-locally">Run Models Locally</a></p>
    </article>
    <footer>
      <nav class="footer-sitemap footer-legal" aria-label="Legal pages"><a href="legal">Legal &amp; Terms</a><a href="privacy">Privacy</a></nav>
    </footer>
  </main>
</body>
</html>
""")

    @app.exception_handler(StarletteHTTPException)
    async def _http_exception_handler(request: Request, exc: StarletteHTTPException):
        # Registered on Starlette's base HTTPException so it also catches
        # the router's own 404 for unknown paths (FastAPI's HTTPException
        # subclasses it, so route-raised errors land here too). Browsers
        # navigating to a missing page get the themed 404 page; API/JSON
        # clients (and every non-404 error) keep the plain JSON contract
        # unchanged.
        accepts_html = "text/html" in request.headers.get("accept", "")
        is_api = "/api/" in request.url.path
        if exc.status_code == 404 and request.method == "GET" and accepts_html and not is_api:
            return HTMLResponse(_not_found_html, status_code=404)
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    def _render_home(template: str, lang: str) -> str:
        jsonld = "\n  ".join(
            jsonld_script_tag(block)
            for block in (
                software_application_jsonld(
                    config.public_url,
                    free_per_day=config.free_cleans_per_day if (config.quota_secret and config.batch_enabled) else 0,
                    batch_price_cents=config.batch_price_cents,
                    batch_max_files=config.batch_max_files,
                    lang=lang,
                ),
                website_jsonld(config.public_url),
            )
        )
        return _inject_base_href(
            inject_context(template, {"PUBLIC_URL": config.public_url, "JSONLD": jsonld}), config.base_path
        )

    _index_source = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    _index_html = _render_home(_index_source, "en")
    _index_fr_html = _render_home(
        french_home.french_home_template(_index_source, (STATIC_DIR / "i18n-fr.js").read_text(encoding="utf-8")), "fr"
    )

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        return HTMLResponse(_index_html)

    @app.get(french_home.PATH, response_class=HTMLResponse)
    def index_fr() -> HTMLResponse:
        return HTMLResponse(_index_fr_html)

    # Legal notice + terms of sale and privacy policy: plain static pages
    # (same i18n system as the homepage), always served, linked from every
    # footer. Rendered once per process like the homepage.
    _legal_html = _inject_base_href(
        inject_context((STATIC_DIR / "legal.html").read_text(encoding="utf-8"), {"PUBLIC_URL": config.public_url}),
        config.base_path,
    )
    _privacy_html = _inject_base_href(
        inject_context((STATIC_DIR / "privacy.html").read_text(encoding="utf-8"), {"PUBLIC_URL": config.public_url}),
        config.base_path,
    )

    @app.get("/legal", response_class=HTMLResponse)
    def legal_page() -> HTMLResponse:
        return HTMLResponse(_legal_html)

    @app.get("/privacy", response_class=HTMLResponse)
    def privacy_page() -> HTMLResponse:
        return HTMLResponse(_privacy_html)

    # Rendered once per process -- the content is a static file, not
    # per-request state, so there's no reason to re-run the Markdown
    # parser on every hit.
    _run_local_html = render_article_page(
        meta=RUN_LOCAL_PAGE_META,
        body_html=render_markdown_to_html((CONTENT_DIR / "run_local.md").read_text(encoding="utf-8")),
        base_path=config.base_path,
        public_url=config.public_url,
        nav_html=_ARTICLE_NAV_HTML,
    )

    @app.get("/run-ai-locally", response_class=HTMLResponse)
    def run_ai_locally() -> HTMLResponse:
        return HTMLResponse(_run_local_html)

    _skill_html = render_article_page(
        meta=SKILL_PAGE_META,
        body_html=render_markdown_to_html((CONTENT_DIR / "skill.md").read_text(encoding="utf-8")),
        base_path=config.base_path,
        public_url=config.public_url,
        nav_html=_ARTICLE_NAV_HTML,
    )

    @app.get("/skill", response_class=HTMLResponse)
    def skill_page() -> HTMLResponse:
        return HTMLResponse(_skill_html)

    # /run-local is the old URL from before this page had its own SEO
    # landing-page route; permanently redirect rather than serving the
    # same content at two URLs (duplicate content / split canonical
    # signal). See https://developers.google.com/search/docs/crawling-indexing/consolidate-duplicate-urls.
    _run_local_redirect_target = config.base_path.rstrip("/") + "/run-ai-locally"

    @app.get("/run-local")
    def run_local_redirect() -> RedirectResponse:
        return RedirectResponse(url=_run_local_redirect_target, status_code=301)

    # --- SEO landing pages --------------------------------------------------------------
    # Each targets a genuinely distinct search intent -- see SEO_PAGE_META's
    # comment and CONTRIBUTING.md before adding another one.

    _seo_pages: dict[str, str] = {}
    for _seo_slug, _seo_meta in SEO_PAGE_META.items():
        _seo_md = (CONTENT_DIR / f"{_seo_slug}.md").read_text(encoding="utf-8")
        _seo_pages[_seo_slug] = render_article_page(
            meta=_seo_meta,
            body_html=render_markdown_to_html(_seo_md),
            base_path=config.base_path,
            public_url=config.public_url,
            nav_html=_ARTICLE_NAV_HTML,
        )

    def _make_seo_route(slug: str, html: str):
        async def _route() -> HTMLResponse:
            return HTMLResponse(html)

        return _route

    for _seo_slug, _seo_html in _seo_pages.items():
        app.add_api_route(
            f"/{_seo_slug}",
            _make_seo_route(_seo_slug, _seo_html),
            methods=["GET"],
            response_class=HTMLResponse,
        )

    # Bilingual landing pages: see ghostmark.web.landing.
    for _landing_path, _landing_html in render_landing_pages(
        base_path=config.base_path, public_url=config.public_url, nav_html=_ARTICLE_NAV_HTML
    ).items():
        app.add_api_route(
            _landing_path, _make_seo_route(_landing_path, _landing_html), methods=["GET"], response_class=HTMLResponse
        )

    # --- AI Watermark Lab -------------------------------------------------------------
    # Every page's HTML is rendered once at startup from Markdown + the
    # capability data in ghostmark.web.lab_data -- the single source of
    # truth every surface (matrix table, per-signal status lines, and the
    # /api/lab/status JSON) reads from, so they can't drift apart.

    _lab_pages: dict[str, str] = {}
    for _slug, _meta in LAB_PAGE_META.items():
        _md_path = CONTENT_DIR / "lab" / ("index.md" if _slug == "" else f"{_slug}.md")
        _context = {"MATRIX_TABLE": lab_data.to_markdown_table()}
        if _slug:
            _context["STATUS_LINE"] = lab_data.to_status_line(_slug_to_key.get(_slug, ""))
        _md_text = inject_context(_md_path.read_text(encoding="utf-8"), _context)
        _lab_pages[_slug] = render_article_page(
            meta=_meta,
            body_html=render_markdown_to_html(_md_text),
            base_path=config.base_path,
            public_url=config.public_url,
            nav_html=_ARTICLE_NAV_HTML,
        )

    @app.get("/lab", response_class=HTMLResponse)
    def lab_index() -> HTMLResponse:
        return HTMLResponse(_lab_pages[""])

    @app.get("/lab/{slug}", response_class=HTMLResponse)
    def lab_page(slug: str) -> HTMLResponse:
        html = _lab_pages.get(slug)
        if html is None:
            raise HTTPException(status_code=404, detail="No such Lab page.")
        return HTMLResponse(html)

    @app.get("/api/lab/status")
    def lab_status() -> dict[str, Any]:
        return {
            "ghostmark_version": __version__,
            "tested_at": lab_data.LAST_REVIEWED,
            "signals": [s.to_dict() for s in lab_data.LAB_SIGNALS],
        }

    # --- Benchmarks ---------------------------------------------------------------------
    # Run once at startup against the real corpus -- not hand-typed numbers.
    # If the corpus or pipeline ever regresses, this page shows it, and so
    # does tests/test_corpus.py (same corpus, same expectations).

    _benchmark_report = run_benchmarks()
    _benchmarks_html = render_article_page(
        meta=BENCHMARKS_PAGE_META,
        body_html=render_markdown_to_html(
            inject_context(
                (CONTENT_DIR / "benchmarks.md").read_text(encoding="utf-8"),
                {
                    "SUMMARY": to_summary_markdown(_benchmark_report),
                    "TABLE": to_markdown_table(_benchmark_report),
                },
            )
        ),
        base_path=config.base_path,
        public_url=config.public_url,
        nav_html=_ARTICLE_NAV_HTML,
    )

    @app.get("/benchmarks", response_class=HTMLResponse)
    def benchmarks_page() -> HTMLResponse:
        return HTMLResponse(_benchmarks_html)

    @app.get("/api/benchmarks")
    def benchmarks_api() -> dict[str, Any]:
        return _benchmark_report.to_dict()

    # --- robots.txt / sitemap.xml --------------------------------------------------------
    # Only ever lists INDEXABLE_PAGES -- no API routes, no per-session
    # download/receipt URLs (those are ephemeral and unique per visitor,
    # never meant to be crawled or indexed).

    _robots_txt = (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /api/\n"
        f"Sitemap: {config.public_url.rstrip('/')}/sitemap.xml\n"
    )

    @app.get("/robots.txt", response_class=PlainTextResponse)
    def robots_txt() -> PlainTextResponse:
        return PlainTextResponse(_robots_txt, media_type="text/plain")

    _sitemap_dates = {meta.path: LANDING_LASTMOD for meta in LANDING_PAGE_META.values()}
    _sitemap_dates[french_home.PATH] = french_home.LASTMOD
    _sitemap_urls = "\n".join(
        # Matches each page's actual <link rel="canonical"> exactly (the
        # homepage's canonical has no trailing slash) -- a sitemap URL that
        # disagreed with its own page's canonical would be a self-inflicted
        # consolidation signal conflict.
        f"  <url><loc>{config.public_url.rstrip('/') if path == '/' else config.public_url.rstrip('/') + path}"
        f"</loc><lastmod>{_sitemap_dates.get(path, lab_data.LAST_REVIEWED)}</lastmod></url>"
        for path in INDEXABLE_PAGES
    )
    _sitemap_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{_sitemap_urls}\n"
        "</urlset>\n"
    )

    @app.get("/sitemap.xml")
    def sitemap_xml() -> PlainTextResponse:
        return PlainTextResponse(_sitemap_xml, media_type="application/xml")

    # --- llms.txt ------------------------------------------------------------------------
    # Machine-readable product summary for LLMs/AI agents (llmstxt.org
    # convention). Every capability and limitation stated here must match the
    # shipped product -- same honesty bar as the receipts and the Lab. A
    # separate llms-full.txt is deliberately NOT served: this file already
    # covers capabilities, formats, verification states, and limits, and a
    # "full" variant would only duplicate it and drift.
    _llms_base = config.public_url.rstrip("/")
    if config.free_cleans_per_day > 0 and config.quota_secret and config.batch_enabled:
        _price = f"{config.batch_price_cents / 100:.2f}"
        _llms_pricing = (
            f"- Hosted web app ({_llms_base}): {config.free_cleans_per_day} free clean per day per "
            f"browser, then EUR {_price} for {config.batch_max_files} cleanings valid {config.lot_hours} hours.\n"
            "- CLI, local web UI, Python package and Skill: free and open source (MIT), no limit."
        )
    else:
        _llms_pricing = "- Free and open source (MIT): hosted web app, CLI, local web UI, Python package and Skill."
    _llms_txt = f"""# MarkMyAss

> Open-source AI watermark, metadata and provenance cleaner with a
> native inspection engine and optional independent verification.

MarkMyAss (engine name: ghostmark) inspects, cleans, and verifies supported
hidden metadata, provenance, and text signals in files and pasted text. It
runs as a hosted web app, a local web UI, a CLI, or a Python package. No
account required; uploads live only in short-lived, isolated sessions.

## Core capabilities

- Hidden/invisible Unicode detection and removal in text (zero-width
  characters, Unicode Tags steganography), preserving load-bearing
  characters by default
- EXIF metadata inspection and removal (JPEG APP1, WebP EXIF chunk, PNG
  eXIf chunk) at the byte/segment level, without re-encoding pixels
- XMP metadata inspection and removal, including multi-segment Extended
  XMP in JPEG
- IPTC IIM metadata inspection and removal (Photoshop 8BIM / APP13)
- PNG text chunk inspection and removal (tEXt, zTXt, iTXt, tIME),
  including AI-generation parameter blocks
- PDF DocInfo and PDF XMP inspection and removal, without altering page
  content
- C2PA / Content Credentials: JUMBF container detection and removal --
  partial support, NOT cryptographic manifest validation
- Native tag-level metadata engine: field-by-field reporting (author,
  creator, software, GPS presence, timestamps, provenance) with no
  external tools required
- Optional independent verification with ExifTool when installed
- Optional C2PA verification with c2patool when installed
- Verification receipts (JSON, HTML, TXT) recording what was detected,
  removed, and verified
- Claude Skill integration: installable skill for Claude Code and
  claude.ai (see {_llms_base}/skill)

## Supported content

Pasted text, plus these file types: .txt, .md, .json, .csv, .pdf, .png,
.jpg, .jpeg, .webp.

## Verification model

- NATIVE CLEAN -- NOT INDEPENDENTLY VERIFIED: MarkMyAss's own engine
  detects nothing after cleaning, but no external verifier was available.
- INDEPENDENTLY VERIFIED CLEAN: an external verifier (ExifTool and/or
  c2patool) independently confirms the cleaned file.
- PARTIAL -- VERIFIER DISAGREEMENT: verifiers disagree. Disagreement is
  always surfaced; it never silently becomes VERIFIED CLEAN.

## Important limitations

- No claim of universal AI watermark removal: "AI watermark" covers
  several distinct mechanisms; only the supported signals above are
  handled.
- No claim that content becomes 100% AI-undetectable.
- No removal of statistical / model-level text watermarks (Claude, GPT,
  Gemini): no public verifiable detector exists, and MarkMyAss does not
  claim to remove what it cannot verify.
- C2PA support is partial: container detection and removal only, not
  cryptographic manifest validation.

## Important pages

- {_llms_base}/ -- main cleaner (inspect, clean, verify, download)
- {_llms_base}/fr -- same cleaner, in French
- {_llms_base}/claude-watermark-remover
- {_llms_base}/claude-watermark-detector
- {_llms_base}/ai-watermark-remover
- {_llms_base}/ai-metadata-cleaner
- {_llms_base}/c2pa-remover
- {_llms_base}/content-credentials-remover
- {_llms_base}/hidden-unicode-remover
- {_llms_base}/real-photo-labeled-ai-instagram -- real photo labeled as AI
  on Instagram: causes, checks, limits
- {_llms_base}/shopify-product-photos-ai-label -- same topic for product
  photos of Shopify stores
- {_llms_base}/fr/photo-reelle-etiquetee-ia-instagram -- Instagram page, in
  French
- {_llms_base}/fr/photos-produit-shopify-etiquette-ia -- Shopify page, in
  French
- {_llms_base}/skill -- install MarkMyAss as a Claude Skill
- {_llms_base}/lab -- AI Watermark Lab (methodology and honest limits)
- {_llms_base}/benchmarks -- measured results from the public test corpus
- {_llms_base}/run-ai-locally -- guide to running open-weight AI models
  locally

## Pricing

{_llms_pricing}

## Open source

- GitHub: https://github.com/bens777/MarkMyAss
- License: MIT

## Related product

- PixaCash: https://pixacash.com -- a resale app that estimates the resale value
  of an item from a single photo. Listed as a recommendation only.

## Principle

Proof, not promises.
"""

    @app.get("/llms.txt", response_class=PlainTextResponse)
    def llms_txt() -> PlainTextResponse:
        return PlainTextResponse(_llms_txt, media_type="text/plain; charset=utf-8")

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "ghostmark": __version__,
            "exiftool_available": exif_verifier.available(),
            "c2patool_available": c2patool_verifier.available(),
        }

    @app.get("/api/config")
    def api_config() -> dict[str, Any]:
        return {
            "mode": config.mode,
            "base_path": config.base_path,
            "public_url": config.public_url,
            "max_upload_mb": config.max_upload_mb,
            "max_text_upload_mb": MAX_TEXT_UPLOAD_MB,
            "session_ttl_minutes": config.session_ttl_seconds // 60,
            "exiftool_available": exif_verifier.available(),
            "exiftool_version": exif_verifier.version(),
            "c2patool_available": c2patool_verifier.available(),
            "c2patool_version": c2patool_verifier.version(),
            "ghostmark_version": __version__,
            "reprocess_profiles": profiles_dict(),
            # True only when the paid batch lot is enabled AND fully
            # configured (see ghostmark.web.batch.install). Never any secret.
            "batch_enabled": getattr(app.state, "batch", None) is not None,
            # Shown in the homepage menu, so the offer is never typed twice.
            "batch_max_files": config.batch_max_files,
            "batch_price_cents": config.batch_price_cents,
        }

    # Public, aggregate-only social-proof numbers. No personal data, no
    # IPs, no filenames, no identifiers -- just two counts. On DB failure
    # this 503s so the frontend hides the block rather than showing 0.
    @app.get("/api/public-stats")
    def public_stats() -> dict[str, int]:
        snap = stats.snapshot()
        if snap is None:
            raise HTTPException(status_code=503, detail="Stats temporarily unavailable.")
        total, last_24h = snap
        return {"files_cleaned_total": total, "files_cleaned_last_24h": last_24h}

    @app.post("/api/inspect/text")
    def inspect_text_route(body: TextIn) -> dict[str, Any]:
        # Same CPU-bound degradation path as large text FILES (see
        # ghostmark.security.TEXT_EXTENSIONS comment) -- reject before any
        # session or processing work is created.
        if len(body.text.encode("utf-8", errors="ignore")) > MAX_TEXT_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"Pasted text is currently limited to {MAX_TEXT_UPLOAD_MB} MB.",
            )
        session_id, session = store.create("text")
        session.text = body.text
        try:
            report = runner.run(inspect_text, body.text)
        except (ServerBusyError, ProcessingTimeoutError) as exc:
            store.drop(session_id)
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {"session_id": session_id, "report": report.to_dict()}

    @app.post("/api/inspect/file")
    async def inspect_file_route(request: Request, file: UploadFile = File(...)) -> dict[str, Any]:
        max_bytes = config.max_upload_mb * 1024 * 1024

        safe_name = sanitize_filename(file.filename or "upload")
        try:
            check_supported(safe_name)
        except UnsupportedFileTypeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        # Text formats have a dedicated, much lower ceiling: their cleaning
        # is CPU-bound and a too-big text job can outlive its timeout as an
        # unkillable worker thread (see ghostmark.security). Enforced here,
        # server-side, BEFORE the body is even read where possible and
        # always before any parsing/processing.
        is_text = suffix_of(safe_name) in TEXT_EXTENSIONS
        effective_max = MAX_TEXT_UPLOAD_BYTES if is_text else max_bytes
        oversize_detail = TEXT_LIMIT_MESSAGE if is_text else f"Upload exceeds the {config.max_upload_mb} MB limit."

        # Reject early from the declared Content-Length when present, before
        # reading any body at all. Content-Length covers the whole multipart
        # body (boundaries + part headers included), so allow a small slack
        # here -- the bounded reader below enforces the EXACT limit on the
        # actual file bytes.
        declared_length = request.headers.get("content-length")
        if declared_length and declared_length.isdigit() and int(declared_length) > effective_max + 64 * 1024:
            raise HTTPException(status_code=413, detail=oversize_detail)

        try:
            data = await _read_upload_bounded(file, effective_max)
        except FileTooLargeError as exc:
            raise HTTPException(status_code=413, detail=oversize_detail) from exc

        if not sniff_mime_matches_extension(data, suffix_of(safe_name)):
            raise HTTPException(status_code=400, detail="File content does not match its extension.")

        session_id, session = store.create("file")
        session.original_name = safe_name
        session.original_path = session.workdir / f"original{Path(safe_name).suffix.lower()}"
        session.original_path.write_bytes(data)

        try:
            # This route is async (it awaits the upload body), so the
            # blocking runner call must go through the threadpool -- calling
            # it directly here would stall the event loop for every other
            # concurrent request.
            report = await run_in_threadpool(runner.run, inspect_file, session.original_path)
        except (ServerBusyError, ProcessingTimeoutError) as exc:
            store.drop(session_id)
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - untrusted file content must never crash the server
            store.drop(session_id)
            log.warning("inspect failed for an uploaded file: %s", exc.__class__.__name__)
            raise HTTPException(status_code=400, detail="Could not inspect this file.") from exc

        # report.target is the real server-side temp path (useful in the
        # CLI, where it's the user's own path shown only to themselves) --
        # never send that to a web client. Swap in the sanitized original
        # filename before serializing.
        report.target = safe_name
        return {"session_id": session_id, "report": report.to_dict()}

    def _count_clean(session: _Session) -> None:
        # Increment the durable "files cleaned" counter exactly once per
        # session, and only after a clean has actually succeeded and
        # produced output. Called ONLY for uploaded-file sessions -- the
        # public metric is "files cleaned", so pasted-text cleans are
        # deliberately excluded. Failed cleans, inspect-only sessions,
        # re-cleans, reloads and repeat downloads never reach here /
        # never double-count.
        #
        # The session is marked counted ONLY after record_clean confirms a
        # durable write. A transient stats failure returns False and leaves
        # the session un-counted so a later attempt can retry -- it can
        # never permanently block this session from counting, and a stats
        # failure never propagates to break the user's actual clean.
        if not session.stats_counted and stats.record_clean():
            session.stats_counted = True

    def _quota_precheck(request: Request, session_id: str, session: _Session):
        """Free daily quota gate for a cleaning. Returns (decision, blocked):
        ``blocked`` is the ready-made HTTP 402 when the browser has used its
        free clean today. Nothing is consumed here -- see _quota_commit."""

        quota: FreeQuota | None = app.state.quota
        if quota is None or session.quota_counted:
            return None, None
        decision = quota.check(request, session_id)
        if decision.allowed:
            return decision, None
        # Today's free clean is used: a paid lot (credits kept server side, per
        # Stripe session, in the commerce DB) may cover this cleaning.
        feature = getattr(app.state, "batch", None)
        row = _pass_lot(request)
        info = feature.lot_info(row) if row is not None else None
        if row is not None and info["state"] == "active":
            payment_id = int(row["id"])
            tag = quota.lot_tag(session_id)
            outcome = feature.store.consume(payment_id, tag)  # reserved now, refunded if the cleaning fails
            if outcome in ("ok", "already"):
                return Decision(True, lot_payment_id=payment_id, lot_tag=tag, lot_reserved=(outcome == "ok")), None
            info = feature.lot_info(feature.lot_by_id(payment_id))  # lost the race for the last credit
        return None, JSONResponse(quota.exhausted_payload(info), status_code=402)

    def _pass_lot(request: Request):
        """The paid-lot row named by this browser's gm_p cookie, or None."""

        quota: FreeQuota | None = app.state.quota
        feature = getattr(app.state, "batch", None)
        payment_id = quota.read_pass(request) if quota is not None and feature is not None else None
        return feature.lot_by_id(payment_id) if payment_id is not None else None

    def _quota_settle(session: _Session, decision) -> None:
        """Give back a reserved lot credit when the cleaning did not succeed."""

        if decision is None or not decision.lot_reserved or session.quota_counted:
            return
        feature = getattr(app.state, "batch", None)
        if feature is not None:
            feature.store.refund(decision.lot_payment_id, decision.lot_tag)

    def _lot_status(decision) -> dict[str, Any] | None:
        """Remaining cleanings after a cleaning paid by a lot (for the page), else None."""

        feature = getattr(app.state, "batch", None)
        if decision is None or decision.lot_payment_id is None or feature is None:
            return None
        row = feature.lot_by_id(decision.lot_payment_id)
        if row is None:
            return None
        info = feature.lot_info(row)
        return {k: info[k] for k in ("credits_total", "cleanings_left", "valid_until")}

    def _quota_commit(response: Response, decision, session: _Session) -> None:
        """Count a SUCCESSFUL cleaning: set gm_q on this very response."""

        quota: FreeQuota | None = app.state.quota
        if quota is None or decision is None:
            return
        session.quota_counted = True
        quota.commit(response, decision)

    @app.post("/api/clean/{session_id}", response_model=None)
    def clean_route(request: Request, response: Response, session_id: str) -> Any:
        session = store.get(session_id)
        decision, blocked = _quota_precheck(request, session_id, session)
        if blocked is not None:
            return blocked
        try:
            return _clean_body(response, session, decision)
        finally:
            _quota_settle(session, decision)

    def _clean_body(response: Response, session: _Session, decision) -> Any:
        try:
            if session.kind == "text":
                if session.text is None:
                    raise HTTPException(status_code=400, detail="No text in this session.")
                cleaned, result = runner.run(clean_text_content, session.text)
                session.cleaned_text = cleaned
                session.clean_result = result
                # Text cleans are intentionally NOT counted -- the public
                # metric is "files cleaned" (uploaded files only).
                payload = result.to_dict()
                payload["cleaned_text"] = cleaned
                _quota_commit(response, decision, session)
                if (lot := _lot_status(decision)) is not None:
                    payload["lot"] = lot
                return payload

            if session.original_path is None:
                raise HTTPException(status_code=400, detail="No file in this session.")
            result = runner.run(clean_file, session.original_path)
        except (ServerBusyError, ProcessingTimeoutError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("clean failed for session: %s", exc.__class__.__name__)
            raise HTTPException(status_code=400, detail="Could not clean this file.") from exc

        session.cleaned_path = Path(result.output)
        session.clean_result = result
        _count_clean(session)
        _quota_commit(response, decision, session)
        # Same redaction as inspect_file_route: result.source/output are the
        # real server-side temp paths -- capture them into the session
        # above first (needed for download/verify), then redact before this
        # goes out over the API.
        cleaned_name = f"{Path(session.original_name).stem}.ghostmark{Path(session.original_name).suffix}"
        result.source = session.original_name
        result.output = cleaned_name
        payload = result.to_dict()
        if (lot := _lot_status(decision)) is not None:
            payload["lot"] = lot
        return payload

    _IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}

    @app.post("/api/reprocess/{session_id}", response_model=None)
    def reprocess_route(request: Request, response: Response, session_id: str, profile: str = "medium",
                        out_format: str | None = None) -> Any:
        """Create a new pixel representation of the session's image, then re-run
        LOCAL inspection on the output. Reports three SEPARATE categories:
        file-level signals, pixel-level change, and statistical (not verifiable)."""
        session = store.get(session_id)
        if session.kind != "file" or session.original_path is None:
            raise HTTPException(status_code=400, detail="No image in this session.")
        # Free for a session that was already cleaned (credit already taken).
        # On a session never cleaned it IS a cleaning (the output is
        # downloadable), so it goes through the same daily gate.
        decision, blocked = _quota_precheck(request, session_id, session)
        if blocked is not None:
            return blocked
        try:
            return _reprocess_body(response, session, decision, profile, out_format)
        finally:
            _quota_settle(session, decision)

    def _reprocess_body(response: Response, session: _Session, decision, profile: str, out_format: str | None) -> Any:
        ext = session.original_path.suffix.lower()
        if ext not in _IMAGE_SUFFIXES:
            raise HTTPException(status_code=400, detail="Reprocess supports images only (PNG, JPEG, WebP).")
        if profile not in PROFILES:
            raise HTTPException(status_code=400, detail="Unknown reprocess profile.")

        try:
            result = runner.run(
                reprocess_image_bytes, session.original_path.read_bytes(), ext, profile, out_format
            )
            out_path = session.workdir / f"reprocessed{result.output_suffix}"
            out_path.write_bytes(result.output_bytes)
            session.reprocessed_path = out_path
            session.reprocess_result = result
            input_report = runner.run(inspect_file, session.original_path)
            file_report = runner.run(inspect_file, out_path)
        except (ServerBusyError, ProcessingTimeoutError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 - untrusted image must never crash the server
            log.warning("reprocess failed for session: %s", exc.__class__.__name__)
            raise HTTPException(status_code=400, detail="Could not reprocess this image.") from exc

        stem = Path(session.original_name).stem
        file_report.target = f"{stem}.reprocessed{result.output_suffix}"
        payload = result.to_dict()
        # Three deliberately-separate categories -- never mixed (see spec).
        payload["file_level"] = file_report.to_dict()
        payload["pixel_level"] = {
            "pixels_changed": result.pixel_changed_pct > 0.0 or result.ssim < 1.0,
            "metrics": payload["metrics"],
        }
        payload["statistical"] = {
            "locally_verifiable": False,
            "note": "Statistical / model-level watermarks such as SynthID are not currently "
                    "locally verifiable. Reprocess does not guarantee their removal.",
        }
        # Observational before/after provenance comparison (read-only; never
        # drives a retry -- see ghostmark.robustness for the boundary).
        payload["robustness"] = build_robustness_report(
            input_report=input_report, output_report=file_report, reprocess_result=result
        )
        payload["download_available"] = True
        payload["output_name"] = f"{stem}.reprocessed{result.output_suffix}"
        # output_bytes are already written to disk for download; don't ship raw bytes in JSON.
        payload.pop("output_bytes", None)
        _quota_commit(response, decision, session)
        if (lot := _lot_status(decision)) is not None:
            payload["lot"] = lot
        return payload

    @app.post("/api/verify/{session_id}")
    def verify_route(session_id: str) -> dict[str, Any]:
        session = store.get(session_id)
        try:
            if session.kind == "text":
                if session.text is None or session.cleaned_text is None:
                    raise HTTPException(status_code=400, detail="Run clean before verify.")
                result = runner.run(verify_text, session.text, session.cleaned_text)
                session.verify_result = result
                return result.to_dict()

            if session.original_path is None or session.cleaned_path is None:
                raise HTTPException(status_code=400, detail="Run clean before verify.")
            result = runner.run(verify_file, session.original_path, session.cleaned_path)
            # Same redaction as inspect_file_route -- result.before/after.target
            # otherwise carry the real server-side temp path.
            result.before.target = session.original_name
            result.after.target = f"{Path(session.original_name).stem}.ghostmark{Path(session.original_name).suffix}"
            session.verify_result = result
            return result.to_dict()
        except (ServerBusyError, ProcessingTimeoutError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    # Optional daily limit on free cleanings (see ghostmark.web.quota).
    # Assigned at the end of create_app; None = unlimited (historical behaviour).
    app.state.quota = None

    @app.get("/api/free-quota/{session_id}")
    def free_quota_route(request: Request, session_id: str) -> JSONResponse:
        """Non-consuming check of today's free quota (the cleaning itself is
        gated by POST /api/clean). Never consumes a credit. A valid
        X-Batch-Session header for an active paid lot earns the 'paid' pass."""

        quota: FreeQuota | None = app.state.quota
        if quota is None:
            return JSONResponse({"limit": 0, "allowed": True})
        feature = getattr(app.state, "batch", None)
        lot_header = request.headers.get(batch.SESSION_HEADER, "").strip()
        access = feature.lot_access(lot_header) if feature is not None and lot_header else None
        if access is not None:
            row, expiry = access
            info = feature.lot_info(row)
            resp = JSONResponse({
                "limit": quota.limit, "allowed": True, "paid_lot": True,
                "cleanings_left": info["cleanings_left"], "valid_until": info["valid_until"],
            })
            quota.grant_pass(resp, int(row["id"]), expiry)  # the cookie only names the payment
            return resp
        if quota.would_allow(request, session_id):
            return JSONResponse({"limit": quota.limit, "allowed": True})
        row = _pass_lot(request)
        info = feature.lot_info(row) if row is not None and feature is not None else None
        return JSONResponse({"limit": quota.limit, "allowed": False, **quota.exhausted_payload(info)})

    @app.get("/api/download/{session_id}")
    def download_route(session_id: str, variant: str = "clean"):
        # Never blocks: the free quota is enforced when cleaning (/api/clean),
        # so whatever was cleaned can always be downloaded.
        return _download_file(session_id, variant)

    def _download_file(session_id: str, variant: str) -> FileResponse:
        session = store.get(session_id)
        stem = Path(session.original_name).stem
        if variant == "reprocess":
            if session.reprocessed_path is None or not session.reprocessed_path.exists():
                raise HTTPException(status_code=400, detail="No reprocessed file available for this session.")
            download_name = f"{stem}.reprocessed{session.reprocessed_path.suffix}"
            return FileResponse(
                session.reprocessed_path,
                filename=download_name,
                media_type="application/octet-stream",
                headers={"Content-Disposition": f'attachment; filename="{download_name}"'},
            )
        if session.kind != "file" or session.cleaned_path is None or not session.cleaned_path.exists():
            raise HTTPException(status_code=400, detail="No cleaned file available for this session.")
        suffix = Path(session.original_name).suffix
        download_name = f"{stem}.ghostmark{suffix}"

        # Deliberately NOT single-use: a Verification Receipt for this same
        # session is typically downloaded right after the cleaned file, so
        # deleting on first download would break that. The TTL sweep (see
        # WebConfig.session_ttl_seconds, 10-15 minutes) is what guarantees
        # cleanup instead.
        return FileResponse(
            session.cleaned_path,
            filename=download_name,
            media_type="application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="{download_name}"'},
        )

    def _build_session_receipt(session: _Session) -> VerificationReceipt:
        if session.verify_result is None:
            raise HTTPException(status_code=400, detail="Run verify before requesting a receipt.")
        if session.kind == "text":
            file_name = "pasted-text"
            before_hash = hashlib.sha256((session.text or "").encode("utf-8")).hexdigest()
            after_hash = hashlib.sha256((session.cleaned_text or "").encode("utf-8")).hexdigest()
        else:
            file_name = Path(session.original_name).stem + ".ghostmark" + Path(session.original_name).suffix
            before_hash = session.clean_result.before_hash if session.clean_result else ""
            after_hash = session.clean_result.after_hash if session.clean_result else ""
        return build_receipt(
            file_name=file_name, before_hash=before_hash, after_hash=after_hash, verify_result=session.verify_result
        )

    @app.get("/api/receipt/{session_id}")
    def receipt_route(session_id: str) -> dict[str, Any]:
        session = store.get(session_id)
        return _build_session_receipt(session).to_dict()

    @app.get("/api/receipt/{session_id}/download")
    def receipt_download_route(session_id: str, format: str = Query("json", pattern="^(json|html|txt)$")):
        session = store.get(session_id)
        receipt = _build_session_receipt(session)
        base_name = Path(receipt.file_name).stem or "ghostmark"

        renderers = {
            "html": (receipt.to_html(), "text/html"),
            "txt": (receipt.to_text(), "text/plain"),
            "json": (receipt.to_json(), "application/json"),
        }
        content, media_type = renderers[format]
        download_name = f"{base_name}.ghostmark-receipt.{format}"

        # PlainTextResponse for all three: it sends the string as-is with no
        # re-serialization, which matters for JSON (json.dumps already ran
        # inside receipt.to_json() -- re-encoding via JSONResponse would
        # just redundantly round-trip it).
        return PlainTextResponse(
            content,
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{download_name}"'},
        )

    @app.delete("/api/session/{session_id}")
    def delete_session(session_id: str) -> dict[str, bool]:
        store.drop(session_id)
        return {"ok": True}

    # --- Paid batch lot (opt-in, hosted only) -----------------------------------------
    # Everything above is the unchanged free tool. The batch lot is an
    # additive module mounted only when GHOSTMARK_BATCH_ENABLED is set and
    # fully configured; it reuses the same runner, cleaners, verifiers,
    # receipts and public counter rather than re-implementing any of them.
    app.state.batch = None
    if config.batch_enabled and config.is_hosted:
        _batch_html = _inject_base_href(
            inject_context((STATIC_DIR / "batch.html").read_text(encoding="utf-8"), {"PUBLIC_URL": config.public_url}),
            config.base_path,
        )
        app.state.batch = batch.install(
            app,
            config=config,
            run=runner.run,
            record_public_clean=stats.record_clean,
            page_html=_batch_html,
            gateway=batch_gateway,
        )

    # Free-download quota: needs a limit, a signing secret AND a batch offer
    # to send visitors to -- otherwise stay unlimited rather than block them
    # with no way forward.
    if config.free_cleans_per_day > 0:
        if not config.quota_secret:
            logging.getLogger("ghostmark.web.quota").warning(
                "GHOSTMARK_FREE_CLEANS_PER_DAY is set but GHOSTMARK_QUOTA_SECRET is missing; free quota stays off"
            )
        elif app.state.batch is None:
            logging.getLogger("ghostmark.web.quota").warning(
                "GHOSTMARK_FREE_CLEANS_PER_DAY is set but the batch offer is not available; free quota stays off"
            )
        else:
            base = config.public_url.rstrip("/") + config.base_path.rstrip("/")
            app.state.quota = FreeQuota(
                limit=config.free_cleans_per_day,
                secret=config.quota_secret,
                checkout_url=f"{base}/batch",
                price_cents=config.batch_price_cents,
                credits=config.batch_max_files,
                lot_hours=config.lot_hours,
                secure=config.is_hosted and config.public_url.startswith("https://"),
                cookie_path=config.base_path,
            )
            logging.getLogger("ghostmark.web.quota").info(
                "free quota enabled: limit=%d", config.free_cleans_per_day
            )
    else:
        logging.getLogger("ghostmark.web.quota").info("free quota disabled: limit=0")

    return app
