// Node harness for tests/test_quota_modal.py: runs the real static/app.js against a
// tiny fake DOM, makes POST api/clean answer 402, and prints what the page did.
// usage: node quota_modal_harness.js <app.js> <i18n.js> <locale> <mode: text|file> <variant: free|exhausted|expired>
// Time is frozen (2026-12-21 10:00 UTC) and the zone is UTC (set by the caller via TZ).
"use strict";
const fs = require("fs");
const vm = require("vm");

const [appPath, i18nPath, locale, mode, variant] = process.argv.slice(2);
const FIXED_NOW = Date.UTC(2026, 11, 21, 10, 0, 0);
class FixedDate extends Date {
  constructor(...a) { if (a.length === 0) super(FIXED_NOW); else super(...a); }
  static now() { return FIXED_NOW; }
}

let activeElement = null;
const docListeners = {};

class El {
  constructor(tag) {
    this.tagName = (tag || "div").toUpperCase();
    this.attrs = {}; this.children = []; this.parentNode = null; this.listeners = {};
    this.classes = new Set(); this._text = ""; this.dataset = {}; this.style = {};
    this.value = ""; this.disabled = false; this.files = [];
    const self = this;
    this.classList = {
      add: (...c) => c.forEach((x) => self.classes.add(x)),
      remove: (...c) => c.forEach((x) => self.classes.delete(x)),
      contains: (c) => self.classes.has(c),
      toggle: (c, on) => { const v = on === undefined ? !self.classes.has(c) : on; v ? self.classes.add(c) : self.classes.delete(c); return v; },
    };
  }
  set className(v) { this.classes = new Set(String(v).split(/\s+/).filter(Boolean)); }
  get className() { return [...this.classes].join(" "); }
  set textContent(v) { this._text = String(v); this.children = []; }
  get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); }
  set innerHTML(v) { this._text = ""; this.children = []; }
  get innerHTML() { return ""; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  set id(v) { this.attrs.id = v; } get id() { return this.attrs.id || ""; }
  set href(v) { this.attrs.href = String(v); } get href() { return this.attrs.href; }
  set target(v) { this.attrs.target = String(v); } get target() { return this.attrs.target; }
  set rel(v) { this.attrs.rel = String(v); } get rel() { return this.attrs.rel; }
  set type(v) { this.attrs.type = String(v); } get type() { return this.attrs.type; }
  set tabIndex(v) { this.attrs.tabindex = String(v); }
  append(...n) { n.forEach((c) => this.appendChild(c)); }
  appendChild(c) { c.parentNode = this; this.children.push(c); return c; }
  remove() {
    if (!this.parentNode) return;
    this.parentNode.children = this.parentNode.children.filter((c) => c !== this);
    this.parentNode = null;
    if (activeElement && !document.contains(activeElement)) activeElement = null;
  }
  contains(n) { for (let x = n; x; x = x.parentNode) if (x === this) return true; return false; }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  removeEventListener() {}
  focus() { activeElement = this; }
  click() { this.dispatch("click", {}); }
  dispatch(t, ev) {
    ev = Object.assign({ target: this, preventDefault() {}, stopPropagation() {} }, ev);
    (this.listeners[t] || []).forEach((f) => f(ev));
  }
  querySelector() { return null; }
  querySelectorAll() { return []; }
  closest() { return null; }
  scrollIntoView() {}
  getBoundingClientRect() { return { top: 0, left: 0, width: 0, height: 0 }; }
}

const byId = {};
const body = new El("body");
const document = {
  body,
  documentElement: new El("html"),
  get activeElement() { return activeElement; },
  getElementById(id) {
    if (!byId[id]) { const e = new El("div"); e.id = id; byId[id] = e; body.appendChild(e); }
    return byId[id];
  },
  contains(n) { return body.contains(n) || document.documentElement.contains(n); },
  createElement: (t) => new El(t),
  querySelector() { return null; },
  querySelectorAll() { return []; },
  addEventListener(t, f, cap) { (docListeners[t] = docListeners[t] || []).push(f); },
  removeEventListener(t, f) { docListeners[t] = (docListeners[t] || []).filter((x) => x !== f); },
};
function press(key, shiftKey) {
  const ev = { key, shiftKey: !!shiftKey, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
  (docListeners.keydown || []).slice().forEach((f) => f(ev));
  return ev;
}
const find = (root, pred) => (pred(root) ? root : root.children.map((c) => find(c, pred)).find(Boolean) || null);

const payload = { code: "free_quota_used", checkout_url: "https://example.test/batch", price_cents: 199, credits: 5, lot_hours: 24 };
const inHours = (h) => FIXED_NOW / 1000 + h * 3600;
if (variant === "exhausted") Object.assign(payload, { code: "lot_exhausted", lot: { credits_total: 5, cleanings_left: 0, valid_until: inHours(3) } });
if (variant === "expired") Object.assign(payload, { code: "lot_expired", lot: { credits_total: 5, cleanings_left: 2, valid_until: inHours(-2) } });
const calls = [];
const fakeFetch = async (url, opts) => {
  calls.push(String(url));
  const json = String(url).startsWith("api/clean/") ? payload : {};
  const status = String(url).startsWith("api/clean/") ? 402 : 200;
  return { ok: status < 400, status, json: async () => json, text: async () => JSON.stringify(json) };
};

const window = {
  addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }),
  location: { href: "", reload() {} }, localStorage: { getItem: () => null, setItem() {} },
};
const ctx = vm.createContext({
  window, document, fetch: fakeFetch, console, setTimeout, clearTimeout, URL, FormData: class { append() {} },
  navigator: { language: locale }, localStorage: window.localStorage, location: window.location,
  requestAnimationFrame: (f) => f(), Intl, JSON, Promise, Number, String, Array, Object, Set, Error, Date: FixedDate, Math,
});
// The real locale engine (formatUntil / lotStatusText live there), then the real app.
vm.runInContext(fs.readFileSync(i18nPath, "utf8"), ctx);
vm.runInContext(fs.readFileSync(appPath, "utf8"), ctx);

const tick = () => new Promise((r) => setImmediate(r));
(async () => {
  await tick();
  const out = {};
  const state = {};
  // User has typed text / chosen a file before cleaning.
  document.getElementById("text-input").value = "my pasted text";
  const opener = document.getElementById("btn-clean");
  opener.focus();
  if (mode === "file") document.getElementById("tab-file").click();
  const keptBefore = document.getElementById("text-input").value;
  document.getElementById("btn-clean").click();
  await tick(); await tick();

  const modal = byId["quota-modal"] && body.contains(byId["quota-modal"]) ? byId["quota-modal"] : find(body, (n) => n.id === "quota-modal");
  out.opened = !!modal;
  const dlg = modal && find(modal, (n) => n.attrs.role === "dialog");
  out.role = dlg && dlg.attrs.role; out.ariaModal = dlg && dlg.attrs["aria-modal"];
  out.title = dlg && find(dlg, (n) => n.tagName === "H2").textContent;
  out.bodyText = dlg && find(dlg, (n) => n.classes.has("modal-body")).textContent;
  const pay = dlg && find(dlg, (n) => n.tagName === "A");
  const close = dlg && find(dlg, (n) => n.tagName === "BUTTON");
  out.pay = pay && { text: pay.textContent, href: pay.attrs.href, target: pay.attrs.target, rel: pay.attrs.rel };
  out.closeText = close && close.textContent;
  out.bodyLocked = body.classes.has("modal-open");
  out.focusOnPay = activeElement === pay;
  out.userInputKept = document.getElementById("text-input").value === keptBefore;
  out.inlineErrorUntouched = document.getElementById("input-error").textContent === "";
  // Focus trap.
  activeElement = close; const t1 = press("Tab"); out.tabWrapsToPay = activeElement === pay && t1.defaultPrevented;
  activeElement = pay; const t2 = press("Tab", true); out.shiftTabWrapsToClose = activeElement === close && t2.defaultPrevented;
  activeElement = opener; press("Tab"); out.tabFromOutsideComesIn = dlg.contains(activeElement);
  // Backdrop click: inside the dialog does nothing, on the backdrop closes.
  dlg.dispatch("mousedown", { target: dlg }); // bubbling is not simulated: the handler is on the backdrop
  out.openAfterInnerClick = body.contains(modal) || !!find(body, (n) => n.id === "quota-modal");
  modal.dispatch("mousedown", { target: modal });
  out.closedByBackdrop = !find(body, (n) => n.id === "quota-modal");
  out.focusRestored = activeElement === opener; out.bodyUnlocked = !body.classes.has("modal-open");
  // Escape.
  document.getElementById("btn-clean").click(); await tick(); await tick();
  out.reopened = !!find(body, (n) => n.id === "quota-modal");
  press("Escape"); out.closedByEscape = !find(body, (n) => n.id === "quota-modal");
  // Close button, and no stacking when a 402 arrives twice.
  document.getElementById("btn-clean").click(); await tick(); await tick();
  document.getElementById("btn-clean").click(); await tick(); await tick();
  out.noStacking = body.children.filter((n) => n.id === "quota-modal").length === 1;
  find(body, (n) => n.id === "quota-modal" && true);
  const c2 = find(find(body, (n) => n.id === "quota-modal"), (n) => n.tagName === "BUTTON");
  c2.click(); out.closedByButton = !find(body, (n) => n.id === "quota-modal");
  console.log(JSON.stringify(out));
  process.exit(0);
})().catch((e) => { console.error(e); process.exit(1); });
