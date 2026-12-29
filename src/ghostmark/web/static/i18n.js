// Locale engine for MarkMyAss. Loaded synchronously in <head> (like
// theme-init.js) so <html lang> is correct from the first paint and, for
// French, the body is held hidden until translation applies (no
// English->French flash). CSP is script-src 'self', so this is an external
// file, never inline.
//
// Only TWO locales exist: "en-US" (universal fallback) and "fr-FR". Any
// browser language starting with "fr" resolves to fr-FR; everything else
// resolves to en-US. A saved manual choice always overrides browser
// detection.
(function () {
  "use strict";

  var SUPPORTED = ["en-US", "fr-FR"];
  var STORAGE_KEY = "markmyass-language";
  var DEFAULT_LOCALE = "en-US";

  // Pure resolver -- no DOM/storage access, so it can be unit-tested
  // directly (see tests/test_i18n.py, executed via Node).
  //   savedChoice: a previously persisted manual choice (or null/invalid)
  //   navigatorLanguage: navigator.language (e.g. "fr-CA", "en-GB", "de-DE")
  function resolveLocale(navigatorLanguage, savedChoice) {
    if (savedChoice === "fr-FR" || savedChoice === "en-US") {
      return savedChoice; // a saved manual choice always wins
    }
    var nav = (navigatorLanguage || "").toLowerCase();
    if (nav.indexOf("fr") === 0) {
      return "fr-FR"; // fr-FR, fr-CA, fr-BE, fr-CH, ... -> fr-FR
    }
    return DEFAULT_LOCALE; // en-US, en-GB, de-DE, es-ES, ... -> en-US
  }

  function readSaved() {
    try {
      return localStorage.getItem(STORAGE_KEY);
    } catch (e) {
      return null; // storage blocked -> fall back to browser detection
    }
  }

  // "14:32" for a time later today, "14:32 (tomorrow)" for the next day, else a
  // short date + time, in the visitor's own time zone. Used for "valid until
  // HH:MM" on the paid lot. Pure (clock and zone are injectable) for tests.
  function formatUntil(expiresAtSeconds, locale, nowMs) {
    var fr = locale === "fr-FR";
    var tag = fr ? "fr-FR" : "en-GB"; // 24-hour clock in both
    var d = new Date(expiresAtSeconds * 1000);
    var now = new Date(nowMs === undefined ? Date.now() : nowMs);
    var time = d.toLocaleTimeString(tag, { hour: "2-digit", minute: "2-digit", hour12: false });
    var startOf = function (x) { return new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime(); };
    var days = Math.round((startOf(d) - startOf(now)) / 86400000);
    if (days <= 0) return time;
    if (days === 1) return time + (fr ? " (demain)" : " (tomorrow)");
    return d.toLocaleDateString(tag, { weekday: "short", day: "numeric", month: "short" }) + " " + time;
  }

  // "3 cleanings left, valid until 14:32" / "3 nettoyages restants, valables jusqu'à 14:32".
  function lotStatusText(remaining, expiresAtSeconds, locale, nowMs) {
    var n = Math.max(0, Number(remaining) || 0);
    var until = formatUntil(expiresAtSeconds, locale, nowMs);
    if (locale === "fr-FR") {
      var s = n > 1 ? "s" : "";
      return n + " nettoyage" + s + " restant" + s + ", valable" + s + " jusqu'à " + until;
    }
    return n + " cleaning" + (n === 1 ? "" : "s") + " left, valid until " + until;
  }

  var api = {
    formatUntil: formatUntil,
    lotStatusText: lotStatusText,
    SUPPORTED: SUPPORTED,
    STORAGE_KEY: STORAGE_KEY,
    DEFAULT_LOCALE: DEFAULT_LOCALE,
    resolveLocale: resolveLocale,
    locale: DEFAULT_LOCALE,
    // Runtime string helper for app.js: returns the French variant when the
    // active locale is fr-FR, otherwise the English source string.
    t: function (en, fr) {
      return this.locale === "fr-FR" && typeof fr === "string" ? fr : en;
    },
    // Remember a language for the pages that serve both (/batch, /legal, /privacy).
    saveLocale: function (loc) {
      if (SUPPORTED.indexOf(loc) === -1) return;
      try {
        localStorage.setItem(STORAGE_KEY, loc);
      } catch (e) {
        /* storage blocked: those pages fall back to the browser language */
      }
    },
    // Persist a manual choice and reload so every surface (static DOM +
    // runtime strings) renders in the chosen locale with no partial state.
    setLocale: function (loc) {
      if (SUPPORTED.indexOf(loc) === -1) return;
      this.saveLocale(loc);
      if (typeof location !== "undefined") location.reload();
    },
  };

  // Browser-only bootstrap. Guarded so `require()` in Node (tests) only gets
  // the pure resolver above and never touches document/localStorage.
  if (typeof document !== "undefined") {
    var root = document.documentElement;
    // "/" and "/fr" are two addresses with their own language, already in the
    // HTML: nothing to detect, translate or redirect there.
    var fixed = root.getAttribute("data-locale");
    var locale = fixed || resolveLocale(
      typeof navigator !== "undefined" ? navigator.language : "",
      readSaved()
    );
    api.locale = locale;
    if (fixed) {
      // Reading /fr is enough for /batch (payment), /legal and /privacy to follow in French.
      if (fixed === "fr-FR") api.saveLocale(fixed);
    } else {
      root.setAttribute("lang", locale);
    }
    if (!fixed && locale === "fr-FR") {
      // Hold the body hidden (see style.css) until i18n-apply.js swaps the
      // English source DOM to French, so there is no mixed-language flash.
      root.setAttribute("data-i18n-pending", "");
      // Failsafe: never leave the page permanently hidden if apply fails.
      setTimeout(function () {
        root.removeAttribute("data-i18n-pending");
      }, 1500);
    }
    window.MarkMyAss = window.MarkMyAss || {};
    for (var k in api) {
      if (Object.prototype.hasOwnProperty.call(api, k)) window.MarkMyAss[k] = api[k];
    }
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = {
      resolveLocale: resolveLocale, SUPPORTED: SUPPORTED, STORAGE_KEY: STORAGE_KEY,
      formatUntil: formatUntil, lotStatusText: lotStatusText,
    };
  }
})();
