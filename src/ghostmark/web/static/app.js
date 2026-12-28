(() => {
  "use strict";

  // Locale helpers. i18n.js (loaded in <head>) resolved the active locale
  // before this runs; a language switch reloads the page, so the locale is
  // fixed for this page view. t(en, fr) returns the French variant when the
  // active locale is fr-FR, else the English source. num() formats numbers
  // in the active locale.
  const MMA = window.MarkMyAss || {};
  const isFr = MMA.locale === "fr-FR";
  const t = (en, fr) => (isFr && typeof fr === "string" ? fr : en);
  const NUM_LOCALE = isFr ? "fr-FR" : "en-US";
  const num = (n) => n.toLocaleString(NUM_LOCALE);

  // Every request path here is RELATIVE (no leading slash) so it resolves
  // against the page's <base href>, which the server injects from
  // GHOSTMARK_BASE_PATH. That is what makes this page work whether it's
  // served at "/" (local `ghostmark ui`) or reverse-proxied under
  // "/ghostmark/" (a subpath deployment) -- see
  // ghostmark.web.app._inject_base_href and DEPLOY.md.
  const API = {
    config: "api/config",
    inspectText: "api/inspect/text",
    inspectFile: "api/inspect/file",
    clean: (id) => `api/clean/${id}`,
    verify: (id) => `api/verify/${id}`,
    download: (id) => `api/download/${id}`,
    reprocess: (id, profile, fmt) =>
      `api/reprocess/${id}?profile=${encodeURIComponent(profile)}` +
      (fmt ? `&out_format=${encodeURIComponent(fmt)}` : ""),
    downloadReprocess: (id) => `api/download/${id}?variant=reprocess`,
    receiptDownload: (id, format) => `api/receipt/${id}/download?format=${format}`,
    publicStats: "api/public-stats",
  };

  // Plain-language "Explain" copy for STEP 1 -- keyed by detector id. This
  // is what separates "here's a table of jargon" from actually telling a
  // non-technical user what was found.
  const EXPLANATIONS = {
    unicode: t(
      "Hidden or invisible characters were found in the text. These can be used to hide instructions or track where text came from.",
      "Des caractères cachés ou invisibles ont été trouvés dans le texte. Ils peuvent servir à dissimuler des instructions ou à pister la provenance du texte."
    ),
    exif: t(
      "Camera/device or export-tool metadata (EXIF) was found embedded in this image.",
      "Des métadonnées d'appareil photo/appareil ou d'outil d'export (EXIF) ont été trouvées intégrées à cette image."
    ),
    xmp: t(
      "XMP metadata was found -- structured info such as the tool or author that created this file.",
      "Des métadonnées XMP ont été trouvées — des informations structurées telles que l'outil ou l'auteur ayant créé ce fichier."
    ),
    iptc: t(
      "IPTC metadata was found -- often used for captions, keywords, or copyright info.",
      "Des métadonnées IPTC ont été trouvées — souvent utilisées pour les légendes, mots-clés ou informations de copyright."
    ),
    png_text: t(
      "Text embedded in this PNG's own metadata chunks was found (comments, software tags, etc).",
      "Du texte intégré aux propres blocs de métadonnées de ce PNG a été trouvé (commentaires, balises logicielles, etc.)."
    ),
    comment: t(
      "A comment segment was found embedded in this file.",
      "Un segment de commentaire a été trouvé intégré à ce fichier."
    ),
    pdf_info: t(
      "This PDF's document-info fields (Title, Author, Producer, etc.) contain data.",
      "Les champs d'informations de document de ce PDF (Titre, Auteur, Producteur, etc.) contiennent des données."
    ),
    pdf_xmp: t(
      "This PDF has an embedded XMP metadata stream.",
      "Ce PDF contient un flux de métadonnées XMP intégré."
    ),
    c2pa: t(
      "A C2PA/JUMBF provenance container was found. MarkMyAss's detection here is heuristic, not a full manifest validation -- see the AI Watermark Lab for details.",
      "Un conteneur de provenance C2PA/JUMBF a été trouvé. La détection de MarkMyAss est ici heuristique, pas une validation complète du manifeste — voir le Labo des filigranes IA pour les détails."
    ),
  };

  function explanationFor(detector) {
    return EXPLANATIONS[detector] || null;
  }

  const state = { mode: "text", sessionId: null, config: null };

  const el = (id) => document.getElementById(id);
  const tabText = el("tab-text");
  const tabFile = el("tab-file");
  const panelText = el("panel-text");
  const panelFile = el("panel-file");
  const textInput = el("text-input");
  const fileInput = el("file-input");
  const dropzone = el("dropzone");
  const chosenFileName = el("chosen-file-name");
  const btnInspect = el("btn-inspect");
  const btnClean = el("btn-clean");
  const btnVerify = el("btn-verify");
  const btnSave = el("btn-save");
  const inputError = el("input-error");
  const resultsSection = el("results-section");
  const cleanSection = el("clean-section");
  const verifySection = el("verify-section");
  const resultsTable = el("results-table");
  const resultsCount = el("results-count");
  const explainPanel = el("explain-panel");
  const explainList = el("explain-list");
  const cleanTable = el("clean-table");
  const lotLeft = el("lot-left");
  const verifyBeforeTable = el("verify-before-table");
  const verifyAfterTable = el("verify-after-table");
  const exiftoolPanel = el("exiftool-panel");
  const verdictPanel = el("verdict-panel");
  const cleanedTextWrap = el("cleaned-text-wrap");
  const cleanedTextOutput = el("cleaned-text-output");
  const arrow1 = el("arrow-1");
  const arrow2 = el("arrow-2");
  const arrow3 = el("arrow-3");
  const privacyNote = el("privacy-note");
  const footerPrivacy = el("footer-privacy");
  const uploadLimitHint = el("upload-limit-hint");
  const receiptDownloads = el("receipt-downloads");
  const receiptJson = el("receipt-json");
  const receiptHtml = el("receipt-html");
  const receiptTxt = el("receipt-txt");
  const labTeaser = el("lab-teaser");
  const pixacashCta = el("pixacash-cta");
  // Deep Reprocess (pixel-level) controls.
  const btnReprocessOpen = el("btn-reprocess-open");
  const reprocessSection = el("reprocess-section");
  const arrowReprocess = el("arrow-reprocess");
  const reprocessProfile = el("reprocess-profile");
  const reprocessFormat = el("reprocess-format");
  const btnReprocessRun = el("btn-reprocess-run");
  const btnReprocessDownload = el("btn-reprocess-download");
  const reprocessResults = el("reprocess-results");
  const reprocessFileTable = el("reprocess-file-table");
  const reprocessMetrics = el("reprocess-metrics");
  const reprocessError = el("reprocess-error");

  async function loadConfig() {
    try {
      const resp = await fetch(API.config);
      const config = await resp.json();
      state.config = config;
      applyConfig(config);
    } catch {
      // Config endpoint is best-effort UI polish -- the app still works
      // with the default (local) copy if this fails.
    }
  }

  function formatPrice(cents) {
    const amount = (cents / 100).toFixed(2);
    return isFr ? `${amount.replace(".", ",")} €` : `€${amount}`;
  }

  function applyConfig(config) {
    const hosted = config.mode === "hosted";
    document.querySelectorAll(".hosted-only").forEach((elm) => elm.classList.toggle("hidden", !hosted));
    // The paid batch link appears only when the server actually has the
    // feature enabled and configured (see /api/config.batch_enabled).
    document.querySelectorAll(".offer-credits").forEach((elm) => { elm.textContent = String(config.batch_max_files); });
    document.querySelectorAll(".offer-price").forEach((elm) => { elm.textContent = formatPrice(config.batch_price_cents); });
    document.querySelectorAll(".batch-only").forEach((elm) => elm.classList.toggle("hidden", !config.batch_enabled));

    if (hosted) {
      privacyNote.textContent = t(
        "Files are processed temporarily on the MarkMyAss server and automatically deleted. We do not retain uploaded files.",
        "Les fichiers sont traités temporairement sur le serveur MarkMyAss puis automatiquement supprimés. Nous ne conservons pas les fichiers téléversés."
      );
      footerPrivacy.textContent = t(
        `Hosted version: files are deleted automatically after processing (max ${config.session_ttl_minutes} minutes).`,
        `Version hébergée : les fichiers sont supprimés automatiquement après traitement (max ${config.session_ttl_minutes} minutes).`
      );
    } else {
      privacyNote.textContent = t(
        "100% local — this copy of MarkMyAss runs on your own computer. Files never leave your device.",
        "100 % local — cette copie de MarkMyAss s'exécute sur votre propre ordinateur. Les fichiers ne quittent jamais votre appareil."
      );
      footerPrivacy.textContent = t(
        "Local MarkMyAss: nothing is ever uploaded anywhere.",
        "MarkMyAss local : rien n'est jamais téléversé où que ce soit."
      );
    }
    if (config.max_upload_mb && config.max_text_upload_mb) {
      // Both numbers come from the server (/api/config), so this copy can
      // never drift from what the backend actually enforces.
      uploadLimitHint.textContent = t(
        `Images & PDFs: up to ${config.max_upload_mb} MB · Text files: up to ${config.max_text_upload_mb} MB.`,
        `Images & PDF : jusqu'à ${config.max_upload_mb} Mo · Fichiers texte : jusqu'à ${config.max_text_upload_mb} Mo.`
      );
    } else if (config.max_upload_mb) {
      uploadLimitHint.textContent = t(
        `Maximum file size: ${config.max_upload_mb} MB.`,
        `Taille de fichier maximale : ${config.max_upload_mb} Mo.`
      );
    }

    // Populate the Deep Reprocess intensity selector from the server's profile
    // catalogue (single source of truth), so labels/descriptions never drift.
    if (reprocessProfile && Array.isArray(config.reprocess_profiles)) {
      reprocessProfile.innerHTML = "";
      const frProfiles = MMA.reprocessProfilesFr || {};
      for (const p of config.reprocess_profiles) {
        const opt = document.createElement("option");
        opt.value = p.name;
        // The server profile catalogue is English; swap in the French
        // label/description (keyed by profile name) when the locale is fr-FR
        // so the dropdown is never mixed-language.
        const loc = isFr && frProfiles[p.name] ? frProfiles[p.name] : p;
        opt.textContent = `${loc.label} — ${loc.description}`;
        if (p.name === "medium") opt.selected = true;
        reprocessProfile.appendChild(opt);
      }
    }
  }

  function showTab(mode) {
    state.mode = mode;
    tabText.classList.toggle("active", mode === "text");
    tabFile.classList.toggle("active", mode === "file");
    panelText.classList.toggle("hidden", mode !== "text");
    panelFile.classList.toggle("hidden", mode !== "file");
  }
  tabText.addEventListener("click", () => showTab("text"));
  tabFile.addEventListener("click", () => showTab("file"));

  fileInput.addEventListener("change", () => {
    const file = fileInput.files[0];
    if (file) {
      chosenFileName.textContent = t(`Selected: ${file.name}`, `Sélectionné : ${file.name}`);
      chosenFileName.classList.remove("hidden");
    }
  });

  ["dragover", "dragenter"].forEach((evt) =>
    dropzone.addEventListener(evt, (e) => {
      e.preventDefault();
      dropzone.classList.add("dragover");
    })
  );
  ["dragleave", "dragend"].forEach((evt) => dropzone.addEventListener(evt, () => dropzone.classList.remove("dragover")));
  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.classList.remove("dragover");
    if (e.dataTransfer.files.length) {
      fileInput.files = e.dataTransfer.files;
      fileInput.dispatchEvent(new Event("change"));
    }
  });

  function statusLabel(status) {
    const labels = {
      found: t("FOUND", "TROUVÉ"),
      not_found: t("NOT FOUND", "ABSENT"),
      unknown: t("UNKNOWN", "INCONNU"),
    };
    return labels[status] || status.toUpperCase();
  }

  // A small spectral ghost glyph, shown briefly next to a newly-detected
  // (FOUND) signal -- purely decorative, the literal status word next to
  // it is what actually conveys the result. See DESIGN_SYSTEM.md.
  const GHOST_GLYPH_SVG =
    '<svg class="ghost-glyph ghost-appear" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false">' +
    '<path d="M4 20V11a6 6 0 0 1 12 0v9l-2-1.6-2 1.6-2-1.6-2 1.6-2-1.6Z" fill="currentColor" opacity="0.75"/>' +
    "</svg>";

  // Same ghost glyph, but shown on a REMOVED row during cleaning -- fades
  // and shrinks out (.ghost-dissolve) rather than fading in, so a trace
  // visibly "dissolves" instead of just silently disappearing from the
  // list. Single play, not a loop.
  const GHOST_DISSOLVE_SVG =
    '<svg class="ghost-glyph ghost-dissolve" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false">' +
    '<path d="M4 20V11a6 6 0 0 1 12 0v9l-2-1.6-2 1.6-2-1.6-2 1.6-2-1.6Z" fill="currentColor" opacity="0.75"/>' +
    "</svg>";

  // A small wax-seal glyph for a clean verification result -- echoes
  // static/art/verify-seal.svg without an extra image request.
  const SEAL_GLYPH_SVG =
    '<svg class="verdict-icon ghost-appear" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false">' +
    '<circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" stroke-width="1.6"/>' +
    '<path d="M8 12.3l2.6 2.6L16 9.4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>' +
    "</svg>";

  // A small fog/ghost glyph for unverified or not-applicable results --
  // "uncharted waters," but the badge text next to it always spells out
  // the literal verdict.
  const FOG_GLYPH_SVG =
    '<svg class="verdict-icon ghost-appear" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false">' +
    '<path d="M4 19V11a6 6 0 0 1 12 0v8l-2-1.5-2 1.5-2-1.5-2 1.5-2-1.5Z" fill="currentColor" opacity="0.6"/>' +
    "</svg>";

  function renderDetections(container, detections) {
    container.innerHTML = "";
    for (const d of detections) {
      const row = document.createElement("div");
      row.className = "signal-row";
      const label = document.createElement("span");
      label.className = "signal-label";
      if (d.status === "found") {
        label.insertAdjacentHTML("beforeend", GHOST_GLYPH_SVG);
      }
      label.appendChild(document.createTextNode(d.label));
      if (d.experimental) {
        const tag = document.createElement("span");
        tag.className = "experimental-tag";
        tag.textContent = t("EXPERIMENTAL / UNVERIFIED", "EXPÉRIMENTAL / NON VÉRIFIÉ");
        label.appendChild(tag);
      }
      const status = document.createElement("span");
      status.className = `signal-status status-${d.status}`;
      status.textContent = statusLabel(d.status);
      row.appendChild(label);
      row.appendChild(status);
      container.appendChild(row);

      // Native tag-level detail: WHAT is inside the container (author,
      // software, GPS, AI-provenance markers, ...), straight from
      // MarkMyAss's own engine -- no external tool involved.
      const fields = (d.details && d.details.fields) || [];
      if (fields.length) {
        const list = document.createElement("ul");
        list.className = "field-list";
        for (const f of fields) {
          const item = document.createElement("li");
          const cat = document.createElement("span");
          cat.className = "field-category";
          cat.textContent = f.category;
          item.appendChild(cat);
          item.appendChild(document.createTextNode(` ${f.tag}`));
          if (f.preview) {
            const val = document.createElement("span");
            val.className = "field-preview";
            val.textContent = ` — ${f.preview}`;
            item.appendChild(val);
          }
          list.appendChild(item);
        }
        container.appendChild(list);
      }
    }
  }

  function renderCleanActions(container, actions) {
    container.innerHTML = "";
    for (const a of actions) {
      const row = document.createElement("div");
      row.className = "signal-row";
      const label = document.createElement("span");
      label.className = "signal-label";
      if (a.removed) {
        label.insertAdjacentHTML("beforeend", GHOST_DISSOLVE_SVG);
      }
      label.appendChild(document.createTextNode(a.label));
      const status = document.createElement("span");
      let cls = "status-not_found";
      let text = t("NOT PRESENT", "ABSENT");
      if (a.failed) {
        cls = "status-unknown";
        text = t("FAILED", "ÉCHEC");
      } else if (a.removed) {
        cls = "status-removed";
        text = t("REMOVED", "SUPPRIMÉ");
      } else if (a.preserved) {
        cls = "status-unverified";
        text = t("PRESERVED", "CONSERVÉ");
      }
      status.className = `signal-status ${cls}`;
      status.textContent = text;
      row.appendChild(label);
      row.appendChild(status);
      container.appendChild(row);
    }
  }

  function renderExiftoolPanel(external, c2pa) {
    exiftoolPanel.innerHTML = "";
    const heading = document.createElement("h3");
    heading.textContent = t("Independent verification", "Vérification indépendante");
    exiftoolPanel.appendChild(heading);

    const body = document.createElement("div");
    const lines = [];
    const unknownVersion = t("unknown version", "version inconnue");

    if (!external || !external.applicable) {
      lines.push(external && external.note ? external.note : t("ExifTool: not applicable to this input.", "ExifTool : non applicable à cette entrée."));
    } else if (!external.available) {
      lines.push(t(
        "ExifTool: unavailable. MarkMyAss's own verification above still applies, but this independent cross-check could not run.",
        "ExifTool : indisponible. La vérification propre à MarkMyAss ci-dessus reste valable, mais ce contrôle croisé indépendant n'a pas pu s'exécuter."
      ));
    } else {
      const version = external.version || unknownVersion;
      lines.push(t(`Verified with ExifTool ${version}`, `Vérifié avec ExifTool ${version}`));
      const remaining = Object.keys((external.tags_by_origin || {}).embedded_metadata || {});
      if (remaining.length === 0) {
        lines.push(t("✓ No embedded metadata found", "✓ Aucune métadonnée intégrée trouvée"));
      } else {
        lines.push(t(
          `⚠ ${remaining.length} embedded metadata tag(s) still present:`,
          `⚠ ${remaining.length} balise(s) de métadonnées intégrées encore présente(s) :`
        ));
        remaining.slice(0, 8).forEach((k) => lines.push(`&nbsp;&nbsp;${k}`));
      }
    }

    if (c2pa && c2pa.applicable) {
      if (!c2pa.available) {
        lines.push(t(
          "c2patool: unavailable (optional). See the AI Watermark Lab for install info.",
          "c2patool : indisponible (optionnel). Voir le Labo des filigranes IA pour l'installation."
        ));
      } else {
        const version = c2pa.version || unknownVersion;
        lines.push(t(`Verified with c2patool ${version}`, `Vérifié avec c2patool ${version}`));
        lines.push(c2pa.found
          ? t("⚠ c2patool still finds a C2PA manifest", "⚠ c2patool trouve toujours un manifeste C2PA")
          : t("✓ c2patool finds no C2PA manifest", "✓ c2patool ne trouve aucun manifeste C2PA"));
      }
    }

    body.innerHTML = lines.join("<br>");
    exiftoolPanel.appendChild(body);
  }

  // "unverified" semantics: MarkMyAss's own native engine confirmed the
  // supported signals are gone, but no independent external verifier
  // (ExifTool/c2patool) was available to corroborate -- so the badge
  // says exactly that instead of a vague "UNVERIFIED".
  const VERDICT_TEXT = {
    verified_clean: t("INDEPENDENTLY VERIFIED CLEAN", "PROPRE — VÉRIFIÉ DE FAÇON INDÉPENDANTE"),
    partial: t("PARTIAL", "PARTIEL"),
    unverified: t("NATIVE CLEAN — NOT INDEPENDENTLY VERIFIED", "PROPRE (MOTEUR NATIF) — NON VÉRIFIÉ DE FAÇON INDÉPENDANTE"),
    not_applicable: t("NOT APPLICABLE", "NON APPLICABLE"),
    failed: t("FAILED", "ÉCHEC"),
  };

  function renderVerdict(summary) {
    verdictPanel.innerHTML = "";
    if (!summary) return;

    const heading = document.createElement("h3");
    heading.textContent = t("Result", "Résultat");
    verdictPanel.appendChild(heading);

    const badge = document.createElement("span");
    badge.className = `verdict-badge verdict-${summary.verdict}`;
    const icon = summary.verdict === "verified_clean" ? SEAL_GLYPH_SVG
      : summary.verdict === "failed" ? ""
      : FOG_GLYPH_SVG;
    if (icon) badge.insertAdjacentHTML("beforeend", icon);
    badge.appendChild(document.createTextNode(VERDICT_TEXT[summary.verdict] || t("UNVERIFIED", "NON VÉRIFIÉ")));
    verdictPanel.appendChild(badge);

    const lines = document.createElement("div");
    lines.style.marginTop = "0.75rem";
    lines.style.fontSize = "0.9rem";
    const pass = t("PASS", "RÉUSSI");
    const fail = t("FAIL", "ÉCHEC");
    const detailLines = [
      t(`MarkMyAss native verification: ${summary.ghostmark_pass ? "PASS" : "FAIL"}`,
        `Vérification native MarkMyAss : ${summary.ghostmark_pass ? pass : fail}`),
    ];
    for (const verifier of summary.external_verifiers || []) {
      if (verifier.passed === null || verifier.passed === undefined) {
        detailLines.push(t(
          `${verifier.label} verification: NOT AVAILABLE / NOT APPLICABLE`,
          `${verifier.label} : NON DISPONIBLE / NON APPLICABLE`
        ));
      } else {
        detailLines.push(t(
          `${verifier.label} verification: ${verifier.passed ? "PASS" : "FAIL"}`,
          `${verifier.label} : ${verifier.passed ? pass : fail}`
        ));
      }
    }
    detailLines.push(t(`C2PA support: ${summary.c2pa_status.toUpperCase()}`,
      `Prise en charge C2PA : ${summary.c2pa_status.toUpperCase()}`));
    lines.innerHTML = detailLines.join("<br>");
    verdictPanel.appendChild(lines);
  }

  function showError(msg) {
    inputError.textContent = msg;
    inputError.classList.remove("hidden");
  }
  function clearError() {
    inputError.classList.add("hidden");
    inputError.textContent = "";
  }

  async function safeJson(resp) {
    try {
      return await resp.json();
    } catch {
      return {};
    }
  }

  // Swaps a button's label to a loading message for the duration of an
  // async operation, then restores it -- a disabled button alone isn't
  // sufficient feedback that something is happening (ui-ux-pro-max:
  // "show feedback during async operations").
  function withLoadingLabel(button, loadingText) {
    const original = button.textContent;
    button.disabled = true;
    button.textContent = loadingText;
    return () => {
      button.disabled = false;
      button.textContent = original;
    };
  }

  async function doInspect() {
    clearError();
    resultsSection.classList.add("hidden");
    cleanSection.classList.add("hidden");
    verifySection.classList.add("hidden");
    arrow1.classList.add("hidden");
    arrow2.classList.add("hidden");
    arrow3.classList.add("hidden");
    const restoreInspect = withLoadingLabel(btnInspect, t("Scanning the cargo…", "On scanne la cargaison…"));
    try {
      let resp;
      if (state.mode === "text") {
        resp = await fetch(API.inspectText, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: textInput.value }),
        });
      } else {
        const file = fileInput.files[0];
        if (!file) {
          showError(t("Choose a file first.", "Choisissez d'abord un fichier."));
          return;
        }
        const form = new FormData();
        form.append("file", file);
        resp = await fetch(API.inspectFile, { method: "POST", body: form });
      }
      if (!resp.ok) {
        const body = await safeJson(resp);
        showError(body.detail || t(`Inspection failed (${resp.status}).`, `Échec de l'inspection (${resp.status}).`));
        return;
      }
      const data = await resp.json();
      state.sessionId = data.session_id;
      renderDetections(resultsTable, data.report.detections);
      const found = data.report.detections.filter((d) => d.status === "found");
      resultsCount.textContent = t(
        `${found.length} supported signal${found.length === 1 ? "" : "s"} detected`,
        `${found.length} signal${found.length === 1 ? "" : "s"} pris en charge détecté${found.length === 1 ? "" : "s"}`
      );

      explainList.innerHTML = "";
      const explanations = found.map((d) => explanationFor(d.detector)).filter(Boolean);
      if (explanations.length) {
        explanations.forEach((text) => {
          const li = document.createElement("li");
          li.textContent = text;
          explainList.appendChild(li);
        });
        explainPanel.classList.remove("hidden");
      } else {
        explainPanel.classList.add("hidden");
      }

      resultsSection.classList.remove("hidden");
      arrow1.classList.remove("hidden");
    } catch (err) {
      showError(String(err));
    } finally {
      restoreInspect();
    }
  }

  async function doClean() {
    const restoreClean = withLoadingLabel(btnClean, t("Clearing the deck…", "On vide le pont…"));
    try {
      clearError();
      const resp = await fetch(API.clean(state.sessionId), { method: "POST" });
      if (!resp.ok) {
        const body = await safeJson(resp);
        if (resp.status === 402) {
          // Today's free clean is used: show the payment message in the page
          // (file and pasted text alike), never the raw JSON.
          showQuotaUsed(body);
          return;
        }
        showError(body.detail || t(`Clean failed (${resp.status}).`, `Échec du nettoyage (${resp.status}).`));
        return;
      }
      const data = await resp.json();
      showLotLeft(data.lot);
      renderCleanActions(cleanTable, data.actions);
      if (state.mode === "text") {
        cleanedTextOutput.value = data.cleaned_text || "";
        cleanedTextWrap.classList.remove("hidden");
      } else {
        cleanedTextWrap.classList.add("hidden");
      }
      cleanSection.classList.remove("hidden");
      arrow2.classList.remove("hidden");
      // Deep Reprocess is an image-only, pixel-level action offered alongside
      // Verify once a file has been cleaned.
      if (btnReprocessOpen) btnReprocessOpen.classList.toggle("hidden", state.mode !== "file");
    } catch (err) {
      showError(String(err));
    } finally {
      restoreClean();
    }
  }

  // After a cleaning paid by the lot: "N cleanings left, valid until HH:MM".
  function showLotLeft(lot) {
    if (!lotLeft) return;
    if (!lot || !lot.valid_until) {
      lotLeft.classList.add("hidden");
      return;
    }
    lotLeft.textContent = MMA.lotStatusText(lot.cleanings_left, lot.valid_until, MMA.locale);
    lotLeft.classList.remove("hidden");
  }

  function renderMetricRows(container, metrics, extra) {
    container.innerHTML = "";
    const bytesWord = t("bytes", "octets");
    const rows = [
      [t("Original dimensions", "Dimensions d'origine"), `${metrics.original_dimensions[0]} × ${metrics.original_dimensions[1]}`],
      [t("Output dimensions", "Dimensions de sortie"), `${metrics.output_dimensions[0]} × ${metrics.output_dimensions[1]}`],
      [t("Original size", "Taille d'origine"), `${num(metrics.original_size_bytes)} ${bytesWord}`],
      [t("Output size", "Taille de sortie"), `${num(metrics.output_size_bytes)} ${bytesWord}`],
      ["SSIM", `${metrics.ssim}`],
      ["PSNR", `${metrics.psnr} dB`],
      [t("Pixels changed", "Pixels modifiés"), `${metrics.pixel_changed_pct}%`],
    ];
    if (extra) rows.push(...extra);
    for (const [label, value] of rows) {
      const row = document.createElement("div");
      row.className = "signal-row";
      const l = document.createElement("span");
      l.className = "signal-label";
      l.textContent = label;
      const v = document.createElement("span");
      v.className = "signal-status status-unverified";
      v.textContent = value;
      row.appendChild(l);
      row.appendChild(v);
      container.appendChild(row);
    }
  }

  function openReprocess() {
    if (!reprocessSection) return;
    reprocessSection.classList.remove("hidden");
    if (arrowReprocess) arrowReprocess.classList.remove("hidden");
    reprocessSection.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function doReprocess() {
    if (!state.sessionId) return;
    if (reprocessError) reprocessError.classList.add("hidden");
    const profile = reprocessProfile ? reprocessProfile.value || "medium" : "medium";
    const fmt = reprocessFormat ? reprocessFormat.value : "";
    const restore = withLoadingLabel(btnReprocessRun, t("Recutting the timber…", "On retaille le bois…"));
    try {
      const resp = await fetch(API.reprocess(state.sessionId, profile, fmt), { method: "POST" });
      if (!resp.ok) {
        const body = await safeJson(resp);
        if (resp.status === 402) {
          showQuotaUsed(body);
          return;
        }
        if (reprocessError) {
          reprocessError.textContent = body.detail || t(`Reprocess failed (${resp.status}).`, `Échec du retraitement (${resp.status}).`);
          reprocessError.classList.remove("hidden");
        }
        return;
      }
      const data = await resp.json();
      showLotLeft(data.lot);
      renderDetections(reprocessFileTable, data.file_level.detections);
      const extra = [
        [t("Profile", "Profil"), `${data.profile} → ${data.output_format}`],
        [t("Operations", "Opérations"), (data.operations || []).join(" → ")],
        [t("Est. compute cost", "Coût de calcul estimé"), `${data.estimated_compute_cost}`],
      ];
      renderMetricRows(reprocessMetrics, data.metrics, extra);
      reprocessResults.classList.remove("hidden");
    } catch (err) {
      if (reprocessError) {
        reprocessError.textContent = String(err);
        reprocessError.classList.remove("hidden");
      }
    } finally {
      restore();
    }
  }

  // Free daily quota: enforced when cleaning (POST /api/clean answers 402 once
  // today's free clean is used), never on the download itself.
  // The 402 opens a modal dialog right away. Nothing in the page is touched
  // (session, pasted text and chosen file stay in place) so the user can pay
  // -- the checkout opens in a new tab -- then come back and click Clean again.
  let quotaDialog = null;

  function showQuotaUsed(info) {
    info = info || {};
    closeQuotaDialog(false);
    const price = formatPrice(Number(info.price_cents) || 199);
    const credits = info.credits || 5;
    const hours = info.lot_hours || 24;
    const isText = state.mode === "text";
    const previouslyFocused = document.activeElement;
    const lot = info.lot || null;
    const offer = t(
      `${credits} cleanings within ${hours} h for ${price}`,
      `${credits} nettoyages pendant ${hours} h pour ${price}`
    );

    let titleText;
    let bodyText;
    if (info.code === "lot_exhausted" || info.code === "lot_expired") {
      const expired = info.code === "lot_expired";
      const total = (lot && lot.credits_total) || credits;
      titleText = expired
        ? t(`Your lot of ${total} cleanings has expired`, `Votre lot de ${total} nettoyages a expiré`)
        : t(`Your lot of ${total} cleanings is used up`, `Votre lot de ${total} nettoyages est utilisé`);
      // "N cleanings left, valid until HH:MM" (an expired lot reports when it ended).
      const status = lot && lot.valid_until
        ? (expired
          ? t(`It ended at ${MMA.formatUntil(lot.valid_until, MMA.locale)}.`, `Il s'est terminé à ${MMA.formatUntil(lot.valid_until, MMA.locale)}.`)
          : MMA.lotStatusText(lot.cleanings_left, lot.valid_until, MMA.locale) + ".")
        : "";
      bodyText = `${status} ${t(`To continue with this ${isText ? "text" : "file"}: ${offer}.`, `Pour continuer avec ${isText ? "ce texte" : "ce fichier"} : ${offer}.`)}`.trim();
    } else {
      titleText = t("Your free clean for today is used", "Votre nettoyage gratuit du jour est utilisé");
      bodyText = t(
        `To continue with this ${isText ? "text" : "file"}: ${offer}. Your first clean of the day stays free every day.`,
        `Pour continuer avec ${isText ? "ce texte" : "ce fichier"} : ${offer}. Votre premier nettoyage du jour reste gratuit chaque jour.`
      );
    }

    const backdrop = document.createElement("div");
    backdrop.className = "modal-backdrop";
    backdrop.id = "quota-modal";

    const dialog = document.createElement("div");
    dialog.className = "modal";
    dialog.setAttribute("role", "dialog");
    dialog.setAttribute("aria-modal", "true");
    dialog.setAttribute("aria-labelledby", "quota-modal-title");
    dialog.setAttribute("aria-describedby", "quota-modal-body");
    dialog.tabIndex = -1;

    const title = document.createElement("h2");
    title.id = "quota-modal-title";
    title.className = "modal-title";
    title.textContent = titleText;

    const body = document.createElement("p");
    body.id = "quota-modal-body";
    body.className = "modal-body";
    body.textContent = bodyText;

    const actions = document.createElement("div");
    actions.className = "modal-actions";

    const pay = document.createElement("a");
    pay.className = "btn primary";
    pay.href = info.checkout_url || "batch";
    // New tab: this page keeps the user's file/text, so they can pay and retry.
    pay.target = "_blank";
    pay.rel = "noopener";
    pay.textContent = t(`Pay ${price} and continue`, `Payer ${price} et continuer`);

    const close = document.createElement("button");
    close.type = "button";
    close.className = "btn secondary";
    close.textContent = t("Close", "Fermer");

    actions.append(pay, close);
    dialog.append(title, body, actions);
    backdrop.appendChild(dialog);
    document.body.appendChild(backdrop);
    document.body.classList.add("modal-open");

    function onKeydown(ev) {
      if (ev.key === "Escape") {
        ev.preventDefault();
        closeQuotaDialog(true);
        return;
      }
      if (ev.key !== "Tab") return;
      // Focus trap: cycle between the dialog's focusable controls only.
      const items = [pay, close];
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;
      if (!dialog.contains(active)) {
        ev.preventDefault();
        first.focus();
      } else if (ev.shiftKey && (active === first || active === dialog)) {
        ev.preventDefault();
        last.focus();
      } else if (!ev.shiftKey && active === last) {
        ev.preventDefault();
        first.focus();
      }
    }
    // Backdrop click closes; clicks inside the dialog do not.
    backdrop.addEventListener("mousedown", (ev) => {
      if (ev.target === backdrop) closeQuotaDialog(true);
    });
    close.addEventListener("click", () => closeQuotaDialog(true));
    document.addEventListener("keydown", onKeydown, true);

    quotaDialog = { backdrop, onKeydown, previouslyFocused };
    pay.focus();
  }

  function closeQuotaDialog(restoreFocus) {
    if (!quotaDialog) return;
    const { backdrop, onKeydown, previouslyFocused } = quotaDialog;
    quotaDialog = null;
    document.removeEventListener("keydown", onKeydown, true);
    backdrop.remove();
    document.body.classList.remove("modal-open");
    if (restoreFocus && previouslyFocused && document.contains(previouslyFocused)) {
      previouslyFocused.focus();
    }
  }

  function doReprocessDownload() {
    window.location.href = API.downloadReprocess(state.sessionId);
  }

  async function doVerify() {
    const restoreVerify = withLoadingLabel(btnVerify, t("Signaling the second observer…", "On appelle le second observateur…"));
    try {
      const resp = await fetch(API.verify(state.sessionId), { method: "POST" });
      if (!resp.ok) {
        const body = await safeJson(resp);
        showError(body.detail || t(`Verify failed (${resp.status}).`, `Échec de la vérification (${resp.status}).`));
        return;
      }
      const data = await resp.json();
      renderDetections(verifyBeforeTable, data.before.detections);
      renderDetections(verifyAfterTable, data.after.detections);
      renderExiftoolPanel(data.external_after, data.c2pa_after);
      renderVerdict(data.verification_summary);
      verifySection.classList.remove("hidden");
      arrow3.classList.remove("hidden");
      btnSave.classList.toggle("hidden", state.mode !== "file");

      receiptJson.href = API.receiptDownload(state.sessionId, "json");
      receiptHtml.href = API.receiptDownload(state.sessionId, "html");
      receiptTxt.href = API.receiptDownload(state.sessionId, "txt");
      receiptDownloads.classList.remove("hidden");
      labTeaser.classList.remove("hidden");
      // Value first, PixaCash second: this card only appears after the
      // user already has their verified result, download and receipts.
      if (pixacashCta) pixacashCta.classList.remove("hidden");
    } catch (err) {
      showError(String(err));
    } finally {
      restoreVerify();
    }
  }

  function doSave() {
    window.location.href = API.download(state.sessionId);
  }

  btnInspect.addEventListener("click", doInspect);
  btnClean.addEventListener("click", doClean);
  btnVerify.addEventListener("click", doVerify);
  btnSave.addEventListener("click", doSave);
  if (btnReprocessOpen) btnReprocessOpen.addEventListener("click", openReprocess);
  if (btnReprocessRun) btnReprocessRun.addEventListener("click", doReprocess);
  if (btnReprocessDownload) btnReprocessDownload.addEventListener("click", doReprocessDownload);

  loadConfig();

  // --- Social proof (real usage counter) -------------------------------------
  // Values come from /api/public-stats (durable aggregate counts, never
  // fabricated). The whole block stays hidden unless the endpoint answers
  // with a real lifetime total >= 1 -- on any failure, or before the first
  // real clean, nothing is shown (never a 0, never a fake number). The
  // 24h line is shown only when its real value meets a small threshold.
  const SOCIAL_PROOF_MIN_TOTAL = 1;
  const socialProof = el("social-proof");
  const socialProofCount = el("social-proof-count");
  const socialProofLabel = el("social-proof-label");

  async function loadSocialProof() {
    if (!socialProof || !socialProofCount) return;
    try {
      const resp = await fetch(API.publicStats);
      if (!resp.ok) return; // stays hidden
      const data = await resp.json();
      const total = data.files_cleaned_total;
      if (typeof total !== "number" || total < SOCIAL_PROOF_MIN_TOTAL) return; // never show 0
      socialProofCount.textContent = num(total);
      if (socialProofLabel) {
        socialProofLabel.textContent = t(
          (total === 1 ? "file" : "files") + " cleaned with MarkMyAss",
          (total === 1 ? "fichier nettoyé" : "fichiers nettoyés") + " avec MarkMyAss"
        );
      }
      socialProof.classList.remove("hidden");
    } catch {
      // Network/parse error -> leave the block hidden, never show fallbacks.
    }
  }

  loadSocialProof();

  // --- Theme toggle ----------------------------------------------------------
  // static/theme-init.js already applied the theme before first paint;
  // this only wires the explicit user control. Saved choice overrides
  // system preference; no saved choice means DARK (the canonical brand
  // identity).
  const themeToggle = el("theme-toggle");

  function syncThemeToggleLabel() {
    if (!themeToggle) return;
    const current = document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark";
    themeToggle.setAttribute("aria-label", current === "dark"
      ? t("Switch to light mode", "Passer en mode clair")
      : t("Switch to dark mode", "Passer en mode sombre"));
  }

  if (themeToggle) {
    syncThemeToggleLabel();
    themeToggle.addEventListener("click", () => {
      const next = document.documentElement.getAttribute("data-theme") === "light" ? "dark" : "light";
      document.documentElement.setAttribute("data-theme", next);
      try {
        localStorage.setItem("markmyass-theme", next);
      } catch {
        // Storage blocked: the choice still applies for this page view.
      }
      syncThemeToggleLabel();
    });
  }

  // --- Mobile hamburger navigation -------------------------------------------
  // Compact dropdown for the secondary nav links only; the PixaCash CTA
  // and theme toggle always stay visible in the header bar. Closes on
  // link click, Escape (focus returns to the button), and outside click.
  const navBurger = el("nav-burger");
  const navLinks = el("nav-links");

  function setMenu(open) {
    if (!navBurger || !navLinks) return;
    navLinks.classList.toggle("open", open);
    navBurger.setAttribute("aria-expanded", open ? "true" : "false");
    navBurger.setAttribute("aria-label", open
      ? t("Close navigation", "Fermer la navigation")
      : t("Open navigation", "Ouvrir la navigation"));
  }

  if (navBurger && navLinks) {
    navBurger.addEventListener("click", () => {
      setMenu(!navLinks.classList.contains("open"));
    });
    navLinks.addEventListener("click", (e) => {
      if (e.target.closest("a")) setMenu(false);
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && navLinks.classList.contains("open")) {
        setMenu(false);
        navBurger.focus();
      }
    });
    document.addEventListener("click", (e) => {
      if (
        navLinks.classList.contains("open") &&
        !navLinks.contains(e.target) &&
        !navBurger.contains(e.target)
      ) {
        setMenu(false);
      }
    });
  }
})();
