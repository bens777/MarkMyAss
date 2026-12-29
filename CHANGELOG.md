# Changelog

All notable changes to MarkMyAss (engine name: GhostMark) are documented in this file.

## Unreleased

### Fixed

- After an update, browsers could show the new pages with the previous CSS and
  JavaScript. Every local CSS and JS address now carries `?v=` and a hash of
  the file, and HTML is sent with `Cache-Control: no-cache`.

### Changed

- **French homepage at `/fr`**: same tool, already in French in the HTML, built
  at startup from `index.html` and the `i18n-fr.js` dictionary. `/` still
  follows the browser language and the visitor's saved choice.
- **Homepage menu** now leads to the Instagram and Shopify pages, in the
  reader's language, and shows the paid offer (number and price from the
  configuration). Skill, Benchmarks and Run Models Locally are in the footer.
- Generic line icons (camera, shopping bag) in front of the two photo links.
- A line under the cleaner links to our Instagram test; the Instagram and
  Shopify pages have a "Clean a photo" link in their header.

### Added

- **Direct checkout links** (`static/checkout.js`): a click opens Stripe
  Checkout; without JavaScript or on any error the link leads to `/batch`.
- **Purchase source** (`src`, closed list) stored in the metadata of the
  Checkout Session and of the payment. It also decides which page a customer
  who cancels returns to. Unknown values are ignored.
- **Four landing pages** (French and English) about real photos wrongly
  labeled as AI: indexable, in the sitemap and `llms.txt`, linked from the
  footers in the reader's language, with the result of our own test.
- **Mandatory terms-of-sale box on Stripe Checkout**, for every purchase
  (`GHOSTMARK_STRIPE_TERMS_CONSENT`, off by default: the terms URL must first
  be set in the Stripe account).
- **Terms of sale: new Article 7, acceptable use.** "Governing law" becomes
  Article 8.
- **Optional question after payment**, kept as anonymous daily totals only.
  Read them with `ghostmark survey`. Privacy policy updated.

### Fixed

- **Homepage no longer scrolls sideways on phones.** The header was too
  wide; up to 520px its partner link now sits on a second line.
- **WebP: C2PA is now detected and removed.** The manifest lives in a `C2PA`
  RIFF chunk that was previously ignored; c2patool verification now covers
  WebP too.
- **Phone photos stay upright after cleaning** (JPEG, PNG, WebP). When the
  EXIF orientation is not the default, the EXIF block is replaced by a
  minimal one holding only that tag -- no device, date, GPS or software.
- **`DEPLOY.md`: the update command could turn payments off.** The guide now
  uses the same compose files as the running site, and covers the payment
  database backup, a post-deploy check and rollback.

### Added

- **Optional daily limit on free cleanings**
  (`GHOSTMARK_FREE_CLEANS_PER_DAY`, default `0` = unlimited, behaviour
  unchanged). One free cleaning per day and per browser, enforced by
  HMAC-signed cookies (`gm_q`: UTC date + counter, `HttpOnly`,
  `SameSite=Lax`; signing key `GHOSTMARK_QUOTA_SECRET`) -- no IP, no
  identifier and nothing stored server-side. It applies to every
  `POST /api/clean/{id}` -- uploaded files AND pasted text, whether or not
  a marking was detected -- and counts each successful cleaning; `gm_q` is
  set on that response. Past the limit `/api/clean` answers HTTP 402 with
  the existing `/batch` checkout page and the homepage shows a bilingual
  (EN/FR) payment popup (modal dialog, never raw JSON), in file and text mode. Re-cleaning or reprocessing
  the same session costs no extra credit (a reprocess of a never-cleaned
  session counts as a cleaning, so it cannot bypass the limit);
  inspection, verification, receipts and `/api/download` are never limited.
  A user with an active paid lot (not expired, cleanings left) is covered by
  it once today's free clean is used (see "Paid lot" below).
  Active only when the secret is set and the batch offer is available; the
  state is logged at startup (`free quota enabled: limit=N`) and
  `docker-compose.prod.yml` now forwards both variables. Tests:
  `tests/test_free_quota.py`. `PRIVACY.md` and the privacy page updated.
- **Neutral credit line and a PixaCash recommendation.** MarkMyAss is no
  longer attributed to any organization (footer, JSON-LD, `llms.txt`,
  README, Skill page: "Free and open source"). PixaCash
  (`https://pixacash.com`, a resale app that estimates an item's resale value
  from a photo) is only recommended: navbar button, homepage card,
  post-verify card, `llms.txt`, Skill page. The deployment guide is now
  `DEPLOY.md`.
- Opt-in **paid lot: 5 cleanings for 24 h for EUR 1.99** (`ghostmark.web.batch`,
  `GHOSTMARK_BATCH_ENABLED`, off by default, hosted mode only). One Stripe
  Checkout payment (one-time, price from `GHOSTMARK_STRIPE_PRICE_ID`,
  re-verified server-side against `GHOSTMARK_BATCH_PRICE_CENTS` EUR) buys
  `GHOSTMARK_BATCH_MAX_FILES` cleanings (default 5, replaces the former 50)
  valid `GHOSTMARK_LOT_HOURS` hours (default 24, bounds 1-72) from the Stripe
  payment's own `created` time (stored as `paid_at`). The legacy
  `GHOSTMARK_LOT_DAYS` is still read when `GHOSTMARK_LOT_HOURS` is absent
  (days x 24, capped at 72 h). Each file or pasted text counts for one
  cleaning; cleaning or reprocessing the same session again and a cleaning
  that fails are free. Cleanings are usable in the single-file tool (once
  today's free clean is used) and, for images/PDFs, on the batch page, which
  still builds one ZIP (kept one hour) from the finished files. The counter
  lives server side in `commerce.db` (`batch_payments.credits_total` /
  `credits_used`, plus a `lot_cleans` table of one-way session hashes; added
  to existing databases automatically -- an old finalized lot becomes spent,
  any other gets the configured count), never in a cookie: `gm_p` only names
  the payment. When the lot is used up or expired, `/api/clean` answers 402
  with code `lot_exhausted` / `lot_expired` and the popup says so, with
  "N cleanings left, valid until HH:MM" (also on the success page).
  `/batch/recover?session_id=cs_...` (the "keep this link" box on the success
  page) re-issues `gm_p` in any browser while the lot is neither expired nor
  used up. No account or e-mail: the Stripe session is verified with Stripe's
  API and recorded once. Past the window, HTTP 410. The free single-file tool
  is unchanged. Tests: `tests/test_lot_credits.py`, `tests/test_free_quota.py`,
  `tests/test_quota_modal.py`.

## [Unreleased]

### Added

- **French (fr-FR) localization of the web homepage**: the homepage and all
  interactive/runtime UI are fully translated into natural French, with a
  small `FR | EN` switcher in the nav. Two locales only (`en-US`, `fr-FR`):
  any browser language starting with `fr` resolves to fr-FR, everything else
  to en-US; a manual choice persists in `localStorage["markmyass-language"]`
  and overrides browser detection. `<html lang>` is set to the active
  locale before first paint, and the body is held hidden until French is
  applied so there is never a mixed-language flash (English is the source
  language and needs no swap). The separate Markdown/SEO/article pages
  remain English for now. Engine: `static/i18n.js` (pure, unit-tested
  resolver) + `static/i18n-fr.js` (translation set) + `static/i18n-apply.js`.
- **Native tag-level metadata engine** (`ghostmark.native`): MarkMyAss
  now reads *inside* the metadata containers it already detected and
  removed -- EXIF/TIFF IFDs (bounded walker, big-endian + little-endian,
  GPS reported presence-only), XMP packets (whitelisted provenance
  properties incl. the standardized AI-generated marker
  `Iptc4xmpExt:DigitalSourceType`; UTF-16 packets transcoded;
  size-capped scanning, no XML parser attack surface), IPTC IIM
  datasets (8BIM walker with extended-length + padding tolerances),
  PNG text chunks (tEXt/zTXt/iTXt with bounded inflation; AI-generator
  keys like `parameters` classified as provenance) and PDF DocInfo.
  Every detection now carries normalized `details.fields` records
  (container, raw tag, category, safe preview), surfaced in the web
  results UI, the JSON/TXT/HTML receipts, and the API. Implemented from
  public specifications with ExifTool studied as a behavioral reference
  only -- see `docs/EXIFTOOL_RESEARCH_MAP.md` for the full research map
  and per-module provenance.
- **Differential test suites against ExifTool as oracle**
  (`tests/integration/test_native_vs_exiftool*.py`): category-level
  agreement on rich fixtures for all four file formats plus an edge
  corpus (big-endian TIFF, UTF-16 XMP, multi-segment Extended XMP,
  out-of-order/null-padded IPTC, vendor-cased UserComment,
  wrapper-less XMP), asserted on inspect AND on clean-to-empty.
- **Extended XMP handled in JPEG**: multi-segment Extended XMP overflow
  segments are now detected as XMP and removed together with the main
  packet (previously a cleaned file could retain overflow XMP data).
- WebP demo fixture; `ghostmark demo` now exercises WebP (6/6 checks).

### Changed

- **Production domain migrated to `https://markmyass.com`** (previously a
  dedicated subdomain of the former host). The apex domain is the only
  canonical host -- `www.markmyass.com` permanently redirects to it (see
  `deploy/Caddyfile.snippet`). `GHOSTMARK_PUBLIC_URL` remains the
  runtime source of truth; canonical URLs, sitemap.xml, robots.txt and
  llms.txt all derive from it.
- Verdict wording now distinguishes native from independent
  verification everywhere: `unverified` renders as **NATIVE CLEAN --
  NOT INDEPENDENTLY VERIFIED**, `verified_clean` as **INDEPENDENTLY
  VERIFIED CLEAN**, `partial` as **PARTIAL -- VERIFIER DISAGREEMENT**
  (web UI + receipts; JSON receipts additionally carry a
  `verdict_label`). ExifTool's role is now: reference implementation,
  differential-testing oracle, optional independent verifier -- never a
  runtime requirement.

## [0.5.0] - 2026-08-13

Technical SEO and public discoverability, built from current Google
Search documentation and real SERP research -- not guesswork, and not
programmatic keyword-swap pages. See `SEO_LAUNCH_CHECKLIST.md` for the
manual Search Console steps this enables.

### Added

- **New canonical hostname**: a dedicated subdomain
  (historical -- superseded by `https://markmyass.com`, see Unreleased).
  `WebConfig`'s default `public_url` now points there (root base path);
  the existing subpath deployment style
  (`GHOSTMARK_BASE_PATH=/ghostmark/`) remains fully supported for anyone
  who prefers it -- see `docker-compose.prod.yml` and
  `deploy/Caddyfile.snippet` (now documents both options).
- **Seven new SEO landing pages**, each targeting a genuinely distinct
  search intent (no doorway-page keyword-swap duplicates -- see
  `tests/test_seo.py`'s similarity guard): `/claude-watermark-remover`,
  `/claude-watermark-detector`, `/ai-watermark-remover`,
  `/ai-metadata-cleaner`, `/c2pa-remover`, `/content-credentials-remover`,
  `/hidden-unicode-remover`. Cross-linked with the existing `/lab` pages
  and each other; every page links back to the actual tool.
- `/run-local` renamed to `/run-ai-locally` (clearer, matches the new
  landing pages' naming); the old URL 301-redirects permanently rather
  than serving duplicate content at two URLs.
- **Structured data** (`ghostmark/web/seo.py`): `SoftwareApplication` and
  `WebSite` JSON-LD on the homepage, `BreadcrumbList` on every landing
  and Lab page. No fabricated `aggregateRating`/`review` -- GhostMark has
  no real review corpus and won't invent one just to qualify for a rich
  result. No `FAQPage` markup: Google removed FAQ rich results from
  Search entirely in 2026, so implementing that schema would have zero
  effect (confirmed via current Search Central documentation before
  deciding not to build it).
- **`/robots.txt`** (allows public pages, disallows `/api/`) and
  **`/sitemap.xml`** (lists exactly the indexable pages, canonical URLs
  only -- no session/download/API routes), both generated from the same
  `INDEXABLE_PAGES` list the test suite checks against.
- Homepage: new H1 ("Claude Watermark Remover & AI Provenance Cleaner"),
  title, and meta description matching actual search intent; an
  originally-drawn OG/Twitter card image (`scripts/generate_og_image.py`,
  built with Pillow -- no external assets, no AI image generation); a
  crawlable footer sitemap linking every page with plain `<a href>`
  (never JavaScript-only navigation).
- `tests/test_seo.py`: every indexable page checked for a 200 status,
  title, description, single H1, correct canonical, no accidental
  `noindex`, only relative internal links; `robots.txt`/`sitemap.xml`
  correctness; structured data validity; and a lightweight anti-doorway
  duplicate-content guard across the new landing pages.
- `SEO_LAUNCH_CHECKLIST.md`: plain-language Google Search Console setup
  steps for the new hostname. Explicit that none of this guarantees
  rankings.

### Changed

- `/lab/claude-watermark` updated to reflect Anthropic's August 11-12,
  2026 confirmation that Claude text watermarking is real (previously
  undocumented publicly) -- source:
  [Anthropic Help Center](https://support.claude.com/en/articles/16266773-how-claude-marks-ai-generated-content).
  GhostMark's own capability is unchanged: no public detector exists yet,
  so the status stays Unknown, now with the primary source cited instead
  of "Anthropic has not published anything."
- Fixed stale `tests/corpus/...` example paths in Lab page content left
  over from the 0.4.0 corpus relocation into `src/ghostmark/corpus/`.
- `PRIVACY.md`/`SECURITY.md` corrected a leftover "deleted immediately
  after download" claim that predated 0.4.0's session-persistence change.



The "moat build": GhostMark repositions from a metadata cleaner to a
public reference lab for AI watermark and provenance verification --
"Proof, not promises." Every claim GhostMark makes is now backed by an
independent check, a reproducible corpus, or an honest "unverified"/
"unknown" label instead of a bare assertion.

### Added

- **Verification Receipt.** `ghostmark verify --receipt PATH` (CLI) and
  `GET /api/receipt/{session}/download?format=json|html|txt` (web) produce
  a downloadable receipt with before/after signal tables, independent
  verifier results, SHA-256 hashes of the original and cleaned files, the
  GhostMark version, and a timestamp. Explicitly labeled a "Verification
  Receipt," not a certificate of authorship -- `receipt.py` bakes in a
  disclaimer that it "is not a certificate of authorship or a claim that
  no other signal could exist." Statistical/model-level watermarks
  (Claude, Gemini, GPT) always render as unverified on the receipt; there
  is no code path that can mark them removed.
- **Five-state verdict system.** `VerificationVerdict` is now
  `VERIFIED_CLEAN` / `PARTIAL` / `UNVERIFIED` / `NOT_APPLICABLE` /
  `FAILED`, computed by `VerificationSummary.verdict` from GhostMark's own
  result plus whichever independent verifiers actually ran. GhostMark can
  never award itself `VERIFIED_CLEAN` -- that requires at least one
  available, applicable external verifier and full agreement; disagreement
  is `PARTIAL`; no verifier able to run at all is `UNVERIFIED`, not
  `PARTIAL`. See `tests/test_verdict.py` for the full decision table.
- **c2patool as a second, optional independent verifier**
  (`C2paToolVerifier` in `independent_verify.py`), alongside ExifTool.
  Runs the official `c2patool` binary read-only against JPEG/PNG/PDF to
  check for a C2PA manifest. Explicitly documented as *not* a
  cryptographic trust/signature validator -- it only reports whether a
  manifest is present, and GhostMark never treats a clean c2patool result
  as proof that a statistical text watermark was removed. Degrades to
  "unavailable" gracefully when the binary isn't installed, and never
  guesses when the tool errors ambiguously. Installed via a multi-stage
  Docker build (`cargo install c2patool` in a throwaway Rust build stage;
  only the compiled binary is copied into the final image).
- **AI Watermark Lab** at `/lab`, with a capability matrix (signal /
  detect / remove / independent verification / status / last tested)
  driven entirely by `web/lab_data.py` -- the same data backs the HTML
  table, the Markdown table, and the new `/api/lab/status` JSON endpoint,
  so they can't drift apart. No signal is ever marked "Yes" for
  independent verification unless a real external tool actually checks
  it. Individual pages at `/lab/claude-watermark`, `/lab/c2pa`,
  `/lab/hidden-unicode`, and `/lab/pdf-metadata`, each with a "Last
  reviewed" date and a correction CTA linking to GitHub issues/PRs. The
  Claude page explicitly separates file/metadata provenance, hidden
  Unicode, and statistical model-level watermarking, and states plainly
  that hidden Unicode is not the Claude statistical watermark.
- **Reproducible benchmark corpus.** Synthetic-only fixtures (no
  copyrighted material) now ship inside the installed package at
  `src/ghostmark/corpus/` (moved from `tests/corpus/` so they're actually
  present in the Docker image, not just the source checkout), with a
  `manifest.json` documenting expected detections before and after
  cleaning. `web/benchmarks.py` runs the real inspect -> clean -> inspect
  -> independently-verify pipeline against every fixture and publishes
  the actual results at `/benchmarks` (human-readable) and
  `/api/benchmarks` (JSON) -- failures are reported, not hidden. The page
  explicitly discloses that the corpus does not include C2PA fixtures.
- **Homepage repositioning**: new headline "Proof, not promises.", trust
  bar (Free / Open source / No account / Independent verification /
  Download your cleaned file), an explicit "No fake '100% undetectable'
  scores" note, an "Explain" panel that translates each detected signal
  into a plain-English sentence, and receipt download buttons
  (JSON/HTML/TXT) alongside the existing cleaned-file download -- the
  cleaned file remains downloadable in every case; nothing was replaced
  with a report-only flow.
- `/health` and `/api/config` now also report `c2patool_available` (and
  `/api/config` reports `c2patool_version`), alongside the existing
  ExifTool fields.

## [0.3.0] - 2026-08-13

### Added

- New `/run-local` page: a developer guide to avoiding provider-side
  provenance at the source by running open-weight models locally, on a
  workstation, or on a rented GPU. Covers hosted-vs-open-weight models
  (with an explicit "no, you can't run the frontier closed models
  locally" answer), a hardware/budget decision matrix, current
  recommended open-weight model families (coding, general reasoning,
  lightweight) with verified official links and license notes, local
  inference tools (Ollama, llama.cpp, vLLM, LM Studio,
  text-generation-webui), GPU rental platforms and when renting beats
  buying, and an explicit "what this page does not claim" honesty
  section. Every external link was checked and returns 200 at time of
  writing; sourced and dated ("Last reviewed"), with a correction CTA
  linking to GitHub issues.
- Content lives in `src/ghostmark/web/content/run_local.md` (Markdown),
  rendered via the new `ghostmark.web.content_render` module -- kept
  separate from rendering logic so future edits don't require touching
  Python. New `markdown` (BSD-3-Clause) dependency for this.
- Subtle, discoverable link from the main cleaner page ("Want to avoid
  provider-side provenance at the source? Learn how to run models
  locally →"), and a link back from the guide to the cleaner. Works
  under both local (`/`) and hosted (`/ghostmark/`) base paths, same as
  the rest of the app.

## [0.2.0] - 2026-08-12

Adds a production-ready public web deployment (subpath deployment, `/ghostmark`)
alongside the existing local CLI/UI, plus a real independent-verification
model backed by ExifTool.

### Fixed

- `sanitize_filename` now strips backslash path components on every OS,
  not just Windows (`pathlib.Path.name` only treats `\` as a separator on
  Windows, so a crafted filename could survive mostly intact on
  Linux/macOS). Caught by CI on `ubuntu-latest`/`macos-latest`.
- Packaging: a duplicated `force-include` entry for the web static assets
  made a real (non-editable) wheel build fail outright -- invisible with
  `pip install -e .`, but broke every Docker build. Fixed by relying on
  `packages` alone, which already includes them.

### Added

- **Independent verification, restructured.** `ExifToolVerifier`
  (`ghostmark/independent_verify.py`) now categorizes every property
  ExifTool reports into `embedded_metadata` / `structural` / `filesystem`
  / `computed` / `unknown`, so file size, computed composites, and
  structural facts (ICC profile, PDF page count, ...) are never confused
  with metadata GhostMark claims to remove. `verify_file()` produces a
  `VerificationSummary` with an explicit `VERIFIED CLEAN` / `PARTIAL` /
  `UNVERIFIED` verdict -- `VERIFIED CLEAN` only when GhostMark's own
  re-inspection AND ExifTool both agree.
- A dedicated real-ExifTool integration test suite
  (`tests/integration/`) and a new CI job, "Independent ExifTool
  Verification", that installs ExifTool on Ubuntu and requires it to
  pass.
- **Public web deployment support**, while local `ghostmark ui` is
  unchanged by default:
  - Reverse-proxy subpath support (`GHOSTMARK_BASE_PATH`) via a
    server-injected `<base href>` and fully relative frontend URLs, so
    the same app works at `/` locally and `/ghostmark/` when hosted.
  - `GHOSTMARK_MODE=hosted` switches the UI's privacy copy to the
    accurate hosted-deployment policy and reveals the promo
    elements (hidden entirely in local mode).
  - Security hardening for public exposure: per-IP rate limiting,
    a concurrent-job cap with per-job timeouts, security response
    headers (CSP, X-Frame-Options, no-sniff), no CORS, magic-byte MIME
    sniffing, a bounded/streaming upload reader, and a configurable
    upload size limit (20 MB by default in production).
  - Session TTL lowered and clamped to a 10-15 minute maximum for the
    hosted deployment; downloads are single-use (the cleaned file and
    its temp directory are deleted immediately after download).
  - `Dockerfile` installs ExifTool via `apt` and runs as a non-root
    user; new `docker-compose.prod.yml`, `deploy/Caddyfile.snippet`, and
    `DEPLOY.md` (formerly under another name).
  - `/health` reports `{"status", "ghostmark", "exiftool_available"}`
    without leaking filesystem paths; new `/api/config` endpoint for the
    frontend's mode-dependent behavior.
- Web UI redesigned around the STEP 1/2/3 (Inspect / Clean / Verify)
  flow with before/after tables, an ExifTool panel, and an explicit
  verdict badge; final button relabeled "Download Clean File"; SEO
  meta/OpenGraph/canonical tags.
- `PRIVACY.md` documenting the local-vs-hosted privacy difference
  explicitly.

## [0.1.0] - 2026-08-12

Initial open-source release.

### Added

- Hidden Unicode detection and cleaning for text, `.md`, `.json`, `.csv`
  (zero-width characters, Unicode "tag" steganography, bidi controls,
  unusual whitespace, variation selectors), with a safety classification
  system so legitimate multilingual text, emoji, code, and Markdown are
  never destroyed.
- EXIF / XMP / IPTC / comment detection and lossless (non-recompressing)
  removal for JPEG, PNG, and WebP, with ICC color profiles always
  preserved.
- PDF DocInfo and XMP metadata detection and removal via `pikepdf`, with
  post-clean structural readability verification.
- Heuristic C2PA/JUMBF container detection and removal for JPEG and PNG,
  clearly labeled as partial/structural rather than full manifest
  validation.
- Honest "unverified" reporting for statistical/model-level text
  watermarks (Claude, Gemini, GPT), with a `StatisticalWatermarkDetector`
  protocol for future real implementations.
- `ghostmark inspect|clean|verify|inspect-text|clean-text|demo|ui` CLI with
  `--json` machine-readable output.
- Local-only web UI (FastAPI + vanilla HTML/CSS/JS), binds to
  `127.0.0.1` only.
- `ghostmark demo` synthetic-fixture end-to-end smoke test.
- One-click launch scripts for Windows, Linux, and macOS.
- Full test suite (pytest) and CI (GitHub Actions, Ubuntu/Windows/macOS).
