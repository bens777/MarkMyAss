// Direct purchase links: <a href="batch" data-checkout-src="..." data-checkout-locale="fr">.
// A click opens Stripe Checkout through POST /api/batch/checkout. Without
// JavaScript, or if anything fails, the link simply leads to /batch.
(function () {
  "use strict";

  var TIMEOUT_MS = 10000;

  function openCheckout(link) {
    var abort = new AbortController();
    var timer = setTimeout(function () { abort.abort(); }, TIMEOUT_MS);
    return fetch("api/batch/checkout", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        locale: link.getAttribute("data-checkout-locale") || "en",
        src: link.getAttribute("data-checkout-src"),
      }),
      signal: abort.signal,
    })
      .then(function (resp) {
        if (!resp.ok) throw new Error("checkout " + resp.status);
        return resp.json();
      })
      .then(function (data) {
        if (!/^https:\/\//.test(data.url || "")) throw new Error("no checkout url");
        return data.url;
      })
      .catch(function () { return link.href; })
      .then(function (url) {
        clearTimeout(timer);
        window.location.href = url;
      });
  }

  document.querySelectorAll("a[data-checkout-src]").forEach(function (link) {
    link.addEventListener("click", function (e) {
      // Leave "open in a new tab" clicks to the browser.
      if (e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
      e.preventDefault();
      if (link.getAttribute("aria-busy") === "true") return; // one payment page per click
      link.setAttribute("aria-busy", "true");
      openCheckout(link);
    });
  });

  // Coming back with the browser's Back button restores the page as it was
  // left: make the links usable again.
  window.addEventListener("pageshow", function () {
    document.querySelectorAll("a[data-checkout-src]").forEach(function (link) {
      link.removeAttribute("aria-busy");
    });
  });
})();
