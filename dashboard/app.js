/* Dukaan Retail sales dashboard.
 *
 * Static, no build step. Fetches the JSON written by export_data.py from ./data/
 * and renders the hero, KPI strip, a monthly Chart.js line chart, a sortable store league
 * table with SVG sparklines, category bars, a channel x payment mix and the
 * data-quality panel. Every value read from the data is inserted with
 * textContent, never innerHTML.
 *
 * English by default; ?lang=so or the visitor's saved choice shows Somali.
 */
(function () {
  "use strict";

  const DATA_FILES = ["meta", "summary", "monthly", "stores", "categories", "channels", "quality"];
  const ALL = "all";
  const PAYMENT_ORDER = ["cash", "zaad", "edahab", "card"]; // fixed slot order: colour follows the entity
  const PAYMENT_NAMES = { cash: "Cash", zaad: "Zaad", edahab: "eDahab", card: "Card", not_recorded: "Not recorded", "other methods": "Other methods" };
  const CHANNEL_NAMES = { in_store: "In store", mobile_app: "Mobile app", phone: "Phone" };
  const REPO_URL = "https://github.com/mahamed7/retail-data-warehouse";
  const THEME_KEY = "dukaan-theme";
  const LANG_KEY = "dukaan-lang";
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const darkQuery = window.matchMedia("(prefers-color-scheme: dark)");

  const state = {
    data: null,
    year: ALL,
    metric: "revenue",
    sort: { key: "revenue", dir: "desc" },
    chart: null,
  };

  // ------------------------------------------------------------------ language
  // English is written in the page and in the code; Somali is looked up here by the English text.
  // web/tests/test_language.py fails when a text has no Somali. No fluent speaker has checked these yet.
  const SOMALI = {
    "Dukaan Retail · Sales Dashboard": "Dukaan Retail · Warbixinta Iibka",
    "Skip to content": "U gudub nuxurka bogga",
    "Year": "Sannadka",
    "All": "Dhammaan",
    "Dukaan Retail sales dashboard": "Warbixinta iibka ee Dukaan Retail",
    "A fictional chain of 8 shops in Somaliland. Every number is synthetic data, loaded into PostgreSQL, modelled and tested with dbt, then published here by CI.":
      "Shirkad mala-awaal ah oo 8 dukaan ku leh Somaliland. Tiro kastaa waa xog la sameeyay oo aan dhab ahayn, lagu shubay PostgreSQL, lagu diyaariyay laguna tijaabiyay dbt, kadibna CI ayaa halkan ku daabacday.",
    "Loading build info…": "Waa la soo rarayaa…",
    "Headline figures": "Tirooyinka ugu muhiimsan",
    "Revenue counts completed orders only. Amounts in USD.": "Dakhligu wuxuu tirinayaa dalabyada dhammaystiran oo keliya. Lacagtu waa USD.",
    "Monthly": "Bil kasta:",
    "Monthly chart measure": "Waxa shaxda bilaha lagu muujinayo",
    "Revenue": "Dakhli",
    "Margin %": "Faa'iido %",
    "Orders": "Dalabyo",
    "Line chart of monthly revenue for 2024 and 2025": "Shax muujinaysa dakhliga bil kasta ee 2024 iyo 2025",
    "Show as table": "U muuji jadwal ahaan",
    "Store league table": "Kala horraynta dukaamada",
    "Select a column heading to sort. Trend shows revenue month by month; the selected year is highlighted.":
      "Taabo cinwaanka tiirka si aad u kala horraysiiso. Isbeddelku wuxuu muujinayaa dakhliga bilba bisha ka dambaysa; sannadka la doortay ayaa la iftiimiyay.",
    "Store performance for the selected year, sortable by column":
      "Waxqabadka dukaamada ee sannadka la doortay, tiir kasta waa lagu kala horraysiin karaa",
    "Revenue by category": "Dakhliga nooc kasta oo alaab ah",
    "Sorted by revenue, with each category's share and gross margin.":
      "Waxaa hor mara kan dakhligiisu badan yahay, oo ay la socdaan qaybtiisa iyo faa'iidadiisa.",
    "Channel and payment mix": "Habka iibka iyo lacag-bixinta",
    "Share of each channel's revenue by payment method.": "Sida dakhliga hab kasta oo iib loogu kala bixiyay.",
    "Data quality handled": "Khaladaadka xogta ee la saxay",
    "Problems in the raw extract that the warehouse fixed on this build, counted by comparing the raw tables with the cleaned models. Whole run, not filtered by year.":
      "Khaladaadkii xogta ceeriin ee la saxay markan, oo lagu tiriyay isbarbardhigga xogta ceeriin iyo tan la nadiifiyay. Waa xogta oo dhan, sannad kuma xidhna.",
    "Synthetic data. Dukaan Retail is fictional.": "Waa xog la sameeyay. Dukaan Retail waa mala-awaal.",
    "Project links": "Xidhiidhada mashruuca",
    "Source on GitHub": "Koodhka GitHub",
    "Star schema": "Qaabka xogta (star schema)",
    "dbt docs & lineage": "Dukumentiyada dbt",
    "Author's portfolio": "Shaqooyinka qoraaga",
    "Cash": "Caddaan",
    "Zaad": "Zaad",
    "eDahab": "eDahab",
    "Card": "Kaadh",
    "Not recorded": "Lama qorin",
    "Other methods": "Habab kale",
    "In store": "Dukaanka gudihiisa",
    "Mobile app": "Abka taleefanka",
    "Phone": "Taleefan",
    "Uncategorised": "Aan la qaybin",
    "Unknown product": "Alaab aan la aqoon",
    "Shop": "Dukaan",
    "revenue": "dakhliga",
    "gross margin %": "faa'iidada %",
    "orders": "dalabyada",
    "Net revenue from completed orders, by calendar month.": "Dakhliga saafiga ah ee dalabyada dhammaystiran, bil kasta.",
    "Gross margin as a share of revenue with a known product cost.":
      "Faa'iidada marka loo qaybiyo dakhliga alaabta qiimaheeda soo iibsiga la yaqaan.",
    "Completed orders, by calendar month.": "Dalabyada dhammaystiran, bil kasta.",
    "{n} pts": "{n} dhibcood",
    "The dashboard data couldn't be loaded": "Xogta warbixinta lama soo rari karin",
    "Browsers block data requests from pages opened straight from disk. Serve the folder instead: run python -m http.server in dashboard/ and open http://localhost:8000.":
      "Barnaamijka internetku ma soo rari karo xogta bog si toos ah looga furay kombiyuutarka. Beddelkeeda ku socodsii python -m http.server gudaha dashboard/ kadibna fur http://localhost:8000.",
    "The JSON files the warehouse exports are missing or unreadable. Try reloading in a minute; if it persists, the latest CI run may have failed.":
      "Faylasha xogtu way maqan yihiin ama lama akhriyi karo. Daqiiqad kadib mar kale isku day; haddii ay sii socoto, cusboonaysiintii ugu dambaysay ayaa laga yaabaa inay fashilantay.",
    "Details: {error}": "Faahfaahin: {error}",
    "Build info unavailable.": "Xogta cusboonaysiinta lama hayo.",
    "The charting library couldn't be loaded, so the monthly figures are shown as a table instead.":
      "Shaxda lama soo rari karin, sidaa darteed tirooyinka bilaha waxaa lagu muujiyay jadwal.",
    "Switch to dark theme": "U beddel midabka madow",
    "Switch to light theme": "U beddel midabka iftiinka leh",
    "Private report": "Warbixin gaar ah",
    "Sample data": "Xog tusaale ah",
    "Computed locally from the synthetic CSVs; CI replaces it on the next push to main.":
      "Waxaa laga xisaabiyay faylasha CSV ee la sameeyay; CI ayaa beddeli doonta.",
    "Built by CI": "Waxaa dhisay CI",
    "Last built": "Markii ugu dambaysay ee la cusboonaysiiyay:",
    "Commit": "Commit",
    "CI run": "Socodsiinta CI",
    "{shop} · Sales Dashboard": "{shop} · Warbixinta Iibka",
    "{shop} sales dashboard": "Warbixinta iibka ee {shop}",
    "Sales from {start} to {end}.": "Iibka laga bilaabo {start} ilaa {end}.",
    "Private sales report for {shop}. Share it only with people who should see these figures.":
      "Warbixin iib oo gaar u ah {shop}. La wadaag oo keliya dadka ay tahay inay arkaan tirooyinkan.",
    "Back to the shop": "Ku noqo dukaanka",
    "all time": "wakhtiga oo dhan",
    "up {n}": "kor u kac {n}",
    "down {n}": "hoos u dhac {n}",
    "unchanged": "isma beddelin",
    "vs {year}": "marka loo eego {year}",
    "{change} versus {year}.": "{change} marka loo eego {year}.",
    "Revenue, {period}": "Dakhliga, {period}",
    "{n} units sold": "{n} xabbo ayaa la iibiyay",
    "Gross margin": "Faa'iidada",
    "{amount} gross profit": "{amount} faa'iido guud",
    "Completed orders": "Dalabyada dhammaystiran",
    "of {n} placed": "{n} dalab laga soo qaaday",
    "Average order value": "Celceliska dalabkii",
    "Return rate": "Heerka soo celinta",
    "{n} orders returned": "{n} dalab ayaa la soo celiyay",
    "Walk-in share": "Macaamiisha aan diiwaan gashanayn",
    "orders with no account": "dalabyo aan macmiil loo qorin",
    "Growth, {current} vs {previous}": "Kobaca, {current} iyo {previous}",
    "Orders\u00a0{orders} · AOV\u00a0{aov}": "Dalabyo\u00a0{orders} · Celcelis\u00a0{aov}",
    "Gross profit": "Faa'iidada guud",
    "on products with a known cost": "alaabta qiimaheeda soo iibsiga la yaqaan",
    "Monthly revenue, {start} to {end}. Peak {amount} in {month}. The monthly table below lists every value.":
      "Dakhliga bil kasta, {start} ilaa {end}. Ugu badnaan {amount}, {month}. Jadwalka bilaha ee hoose ayaa muujinaya tiro kasta.",
    "{amount} in {month}": "{amount}, {month}",
    "{n} completed orders": "{n} dalab oo dhammaystiran",
    "vs": "iyo",
    "and": "iyo",
    "{year}: {n} months": "{year}: {n} bilood",
    "Line chart of monthly {metric} for {years} ({totals}). The table below lists every value.":
      "Shax muujinaysa {metric} bil kasta ee {years} ({totals}). Jadwalka hoose ayaa muujinaya tiro kasta.",
    "Change: {n}": "Isbeddel: {n}",
    "Month": "Bisha",
    "AOV": "Celcelis",
    "Monthly revenue, margin and completed orders": "Dakhliga, faa'iidada iyo dalabyada dhammaystiran ee bil kasta",
    "Store": "Dukaan",
    "Margin": "Faa'iido",
    "Returns": "Soo celin",
    "Trend": "Isbeddel",
    "Return rate: returned / (completed + returned) orders":
      "Heerka soo celinta: dalabyada la soo celiyay / (dhammaystiran + la soo celiyay)",
    "Monthly revenue {start} to {end}: from {first} to {last}, peak {amount} in {month}":
      "Dakhliga bil kasta {start} ilaa {end}: laga bilaabo {first} ilaa {last}, ugu badnaan {amount}, {month}",
    "Revenue rank": "Kaalinta dakhliga",
    "{amount} revenue ({share} of total)": "{amount} dakhli ({share} wadarta)",
    "Margin unknown: product missing from the catalogue": "Faa'iidada lama yaqaan: alaabtu kuma jirto liiska",
    "{n} gross margin": "{n} faa'iido",
    "margin n/a": "faa'iido lama hayo",
    "{n} margin": "{n} faa'iido",
    "{amount} ({share} of channel revenue)": "{amount} ({share} dakhliga habkan iibka)",
    "{amount} · {share} of revenue": "{amount} · {share} dakhliga",
    "duplicate customer rows removed": "saf oo macaamiil soo noqnoqday ayaa la saaray",
    "{raw} raw rows became {clean} unique customers.": "{raw} saf oo ceeriin ah waxay noqdeen {clean} macmiil oo kala duwan.",
    "re-sent orders collapsed": "dalab oo mar kale la soo diray ayaa la mideeyay",
    "{raw} raw rows became {clean} orders; the latest version of each wins.":
      "{raw} saf oo ceeriin ah waxay noqdeen {clean} dalab; waxaa la qaatay nuqulkii ugu dambeeyay.",
    "walk-in orders": "dalab oo aan macmiil lahayn",
    "{share} of orders have no customer; they map to the Walk-in member (customer_key = -1).":
      "{share} dalabyada ma laha macmiil; waxaa lagu xidhay Walk-in (customer_key = -1).",
    "order lines with an unknown product": "sadar oo alaabtoodu aan la aqoon",
    "{n} product ids missing from the catalogue. {amount} of revenue kept under Unknown product, with margin left null.":
      "{n} alaab ayaa ka maqan liiska. {amount} oo dakhli ah waxaa lagu hayaa alaab aan la aqoon, faa'iido la'aan.",
    "blank discounts read as $0": "qiimo-dhimis madhan oo loo akhriyay $0",
    "{share} of order lines had no discount value.": "{share} sadarrada dalabyada ma lahayn qiimo-dhimis.",
    "Empty discount fields mean no discount.": "Meesha qiimo-dhimista ee madhani waa qiimo-dhimis la'aan.",
    "emails trimmed and lower-cased": "iimayl ayaa la hagaajiyay",
    "Plus {n} blank emails stored as null.": "Waxaa dheer {n} iimayl oo madhan.",
    "Fixed in": "Waxaa lagu saxay",
    "Revenue counts completed orders only. Amounts in {currency}.":
      "Dakhligu wuxuu tirinayaa dalabyada dhammaystiran oo keliya. Lacagtu waa {currency}.",
    "Showing {year}, compared with {previous}. Revenue counts completed orders only.":
      "Waxaa muuqda {year}, oo la barbar dhigay {previous}. Dakhligu wuxuu tirinayaa dalabyada dhammaystiran oo keliya.",
    "Showing {year}. Revenue counts completed orders only.":
      "Waxaa muuqda {year}. Dakhligu wuxuu tirinayaa dalabyada dhammaystiran oo keliya.",
  };
  const MONTHS_SO = ["Janaayo", "Febraayo", "Maarso", "Abriil", "Maajo", "Juun", "Luulyo", "Agoosto", "Sebtembar", "Oktoobar", "Nofembar", "Diseembar"];
  const MONTHS_SO_SHORT = ["Jan", "Feb", "Mar", "Abr", "Maj", "Jun", "Lul", "Ago", "Seb", "Okt", "Nof", "Dis"];
  const LANGUAGE_NAMES = { en: "English", so: "Soomaali" };
  const askedLanguage = new URLSearchParams(window.location.search).get("lang");
  const LANG = pickLanguage();

  /** ?lang= wins over the visitor's saved choice; English when neither is one we have. */
  function pickLanguage() {
    let savedLanguage = null;
    try { savedLanguage = localStorage.getItem(LANG_KEY); } catch (e) { /* storage unavailable */ }
    return [askedLanguage, savedLanguage].find((code) => ["en", "so"].includes(code)) || "en";
  }

  /** The text in the reader's language, with each {name} replaced by its value. */
  function t(english, values = {}) {
    const text = LANG === "so" && typeof SOMALI[english] === "string" ? SOMALI[english] : english;
    return text.replace(/\{(\w+)\}/g, (whole, name) => (name in values ? values[name] : whole));
  }

  /** Translate what index.html says before the data arrives. */
  function translatePage() {
    if (LANG === "en") return;
    document.documentElement.lang = LANG;
    document.title = t(document.title);
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const node = walker.currentNode;
      node.data = node.data.replace(/\S[^]*\S|\S/, (words) => t(words.replace(/\s+/g, " "))); // keeps the spaces around it
    }
    document.querySelectorAll("[aria-label]").forEach((el) => el.setAttribute("aria-label", t(el.getAttribute("aria-label"))));
  }

  /** Shops can switch language; the public demo stays as it is unless a language was asked for. */
  function setupLanguageSwitch() {
    if ((state.data.meta || {}).demo !== false && LANG === "en" && !askedLanguage) return;
    const next = LANG === "so" ? "en" : "so";
    const button = h("button", { class: "icon-btn lang-btn", type: "button", lang: next, title: LANGUAGE_NAMES[next], "aria-label": LANGUAGE_NAMES[next], text: next.toUpperCase(),
      onclick: () => {
        try { localStorage.setItem(LANG_KEY, next); } catch (e) { /* the address carries it */ }
        const url = new URL(window.location.href);
        url.searchParams.set("lang", next);
        window.location.assign(url);
      } });
    $("theme-toggle").before(button);
    button.parentElement.classList.add("has-lang");
  }

  // ------------------------------------------------------------------ formatting
  const nf = (opts) => new Intl.NumberFormat("en-US", opts);
  /** Money in the shop's currency; a code Intl doesn't know (SLSH) is written after the number. */
  function moneyFormat(currency, opts) {
    if (/^[A-Z]{3}$/.test(currency)) return nf({ style: "currency", currency, ...opts });
    const number = nf(opts);
    return { format: (v) => `${number.format(v)} ${currency}` };
  }
  function setCurrency(currency) {
    F.usd = moneyFormat(currency, { maximumFractionDigits: 0 });
    F.usd2 = moneyFormat(currency, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    F.usdCompact = moneyFormat(currency, { notation: "compact", maximumFractionDigits: 1 });
  }
  const F = {
    int: nf({ maximumFractionDigits: 0 }),
    pct: nf({ style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 }),
    pct0: nf({ style: "percent", maximumFractionDigits: 0 }),
    signedPct: nf({ style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1, signDisplay: "exceptZero" }),
    signed1: nf({ minimumFractionDigits: 1, maximumFractionDigits: 1, signDisplay: "exceptZero" }),
  };
  setCurrency("USD");
  const dash = "–";
  const fmt = (formatter, value) => (value === null || value === undefined || Number.isNaN(value) ? dash : formatter.format(value));
  const usd = (v) => fmt(F.usd, v);
  const usd2 = (v) => fmt(F.usd2, v);
  const usdCompact = (v) => (v !== null && v !== undefined && Math.abs(v) < 1000 ? usd(v) : fmt(F.usdCompact, v));
  const int = (v) => fmt(F.int, v);
  const pct = (v) => fmt(F.pct, v);
  const signedPct = (v) => fmt(F.signedPct, v);
  const pts = (v) => (v === null || v === undefined ? dash : t("{n} pts", { n: F.signed1.format(v * 100) }));
  const pretty = (id) => String(id).replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
  const channelName = (c) => t(CHANNEL_NAMES[c] || pretty(c));
  const paymentName = (p) => t(PAYMENT_NAMES[p] || pretty(p));

  const monthFmt = new Intl.DateTimeFormat("en-US", { month: "short", year: "numeric", timeZone: "UTC" });
  const monthLabel = (ym) => (LANG === "so"
    ? `${MONTHS_SO_SHORT[Number(ym.slice(5, 7)) - 1]} ${ym.slice(0, 4)}`
    : monthFmt.format(new Date(`${ym}-01T00:00:00Z`)));
  /** A day in words. Browsers have no Somali month names, so those are ours. */
  function dayLabel(when, dateStyle) {
    if (LANG !== "so") return new Intl.DateTimeFormat("en-GB", { dateStyle, timeZone: "UTC" }).format(when);
    return `${when.getUTCDate()} ${(dateStyle === "long" ? MONTHS_SO : MONTHS_SO_SHORT)[when.getUTCMonth()]} ${when.getUTCFullYear()}`;
  }

  const METRICS = {
    revenue: { name: t("revenue"), axis: usdCompact, value: usd, sub: t("Net revenue from completed orders, by calendar month."), zero: true },
    margin_pct: { name: t("gross margin %"), axis: (v) => fmt(F.pct0, v), value: pct, sub: t("Gross margin as a share of revenue with a known product cost."), zero: false },
    completed_orders: { name: t("orders"), axis: int, value: int, sub: t("Completed orders, by calendar month."), zero: true },
  };

  // ------------------------------------------------------------------ DOM helpers
  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    applyAttrs(el, attrs);
    for (const child of children.flat()) {
      if (child === null || child === undefined || child === false) continue;
      el.append(child instanceof Node ? child : String(child));
    }
    return el;
  }

  function s(tag, attrs, ...children) {
    const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    applyAttrs(el, attrs);
    for (const child of children.flat()) if (child) el.append(child);
    return el;
  }

  function applyAttrs(el, attrs) {
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === null || value === undefined || value === false) continue;
      if (key === "class") el.setAttribute("class", value);
      else if (key === "text") el.textContent = value;
      else if (key === "style") el.style.cssText = value;
      else if (key.startsWith("on") && typeof value === "function") el.addEventListener(key.slice(2), value);
      else el.setAttribute(key, value === true ? "" : value);
    }
  }

  const $ = (id) => document.getElementById(id);
  const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

  function arrowIcon(direction) {
    const d = direction === "up" ? "M6 2.5 10 8H2z" : direction === "down" ? "M6 9.5 2 4h8z" : "M2 6h8";
    return s("svg", { viewBox: "0 0 12 12", "aria-hidden": "true" },
      s("path", { d, fill: direction === "flat" ? "none" : "currentColor", stroke: "currentColor", "stroke-width": direction === "flat" ? "2" : "0" }));
  }

  // ------------------------------------------------------------------ motion
  const MOTION_MS = 900;
  const easeOut = (t) => 1 - Math.pow(1 - t, 4);

  /** Call step(0..1) every frame. A timer guarantees the end state if frames are throttled. */
  function tween(step, duration = MOTION_MS) {
    let done = false;
    const start = performance.now();
    const finish = () => { if (!done) { done = true; step(1); } };
    const frame = (now) => {
      if (done) return;
      const t = Math.min(1, Math.max(0, (now - start) / duration));
      if (t >= 1) { finish(); return; }
      step(easeOut(t));
      requestAnimationFrame(frame);
    };
    requestAnimationFrame(frame);
    setTimeout(finish, duration + 150);
  }

  const canAnimate = () => !reducedMotion && document.visibilityState === "visible";

  /** A number that counts from its last shown value; screen readers only get the final one. */
  const shownNumbers = new Map();
  function countUp(key, to, format) {
    const from = shownNumbers.get(key) || 0;
    shownNumbers.set(key, to);
    if (!canAnimate() || typeof to !== "number" || from === to) return h("span", { text: format(to) });
    const visual = h("span", { "aria-hidden": "true", text: format(from) });
    tween((p) => { visual.textContent = format(p === 1 ? to : from + (to - from) * p); });
    return h("span", {}, visual, h("span", { class: "sr-only", text: format(to) }));
  }

  /** Slide a segmented control's background to its selected button. */
  function moveThumb(group) {
    const on = group.querySelector('[aria-checked="true"], [aria-pressed="true"]');
    if (!on) return;
    group.style.setProperty("--x", `${on.offsetLeft}px`);
    group.style.setProperty("--w", `${on.offsetWidth}px`);
    requestAnimationFrame(() => group.classList.add("is-ready"));
  }
  const moveThumbs = () => document.querySelectorAll(".segmented").forEach(moveThumb);

  /** Fade sections in as they scroll into view, and draw their marks at that moment. */
  function setupReveal() {
    const cards = document.querySelectorAll("main .card, .kpis");
    if (reducedMotion || !("IntersectionObserver" in window)) return;
    cards.forEach((el) => el.classList.add("reveal"));
    const observer = new IntersectionObserver((entries) => entries.forEach((entry) => {
      if (!entry.isIntersecting) return;
      observer.unobserve(entry.target);
      entry.target.classList.add("in");
      if (entry.target.contains($("monthly-chart"))) drawChartIn();
      if (entry.target.contains($("quality"))) renderQuality();
    }), { threshold: 0.12 });
    cards.forEach((el) => observer.observe(el));
  }

  // ------------------------------------------------------------------ tooltip
  const tip = $("tip");

  function showTip(lines, x, y) {
    tip.replaceChildren(...lines.map((line, i) => h("div", { class: i === 0 ? null : "tip-muted" }, i === 0 ? h("strong", { text: line }) : line)));
    tip.classList.add("show");
    const pad = 12;
    const rect = tip.getBoundingClientRect();
    let left = x + pad;
    let top = y + pad;
    if (left + rect.width > window.innerWidth - 8) left = Math.max(8, x - rect.width - pad);
    if (top + rect.height > window.innerHeight - 8) top = Math.max(8, y - rect.height - pad);
    tip.style.left = `${left}px`;
    tip.style.top = `${top}px`;
  }

  function hideTip() {
    tip.classList.remove("show");
  }

  /** Hover and keyboard-focus tooltip for a mark; the same text is its accessible name. */
  function attachTip(el, lines) {
    el.setAttribute("tabindex", "0");
    el.setAttribute("aria-label", lines.join(", "));
    el.addEventListener("pointermove", (e) => showTip(lines, e.clientX, e.clientY));
    el.addEventListener("pointerleave", hideTip);
    el.addEventListener("focus", () => {
      const r = el.getBoundingClientRect();
      showTip(lines, r.left + r.width / 2, r.bottom);
    });
    el.addEventListener("blur", hideTip);
  }

  // ------------------------------------------------------------------ loading
  async function loadJSON(name) {
    const response = await fetch(`data/${name}.json`, { cache: "no-cache" });
    if (!response.ok) throw new Error(`data/${name}.json returned HTTP ${response.status}`);
    return response.json();
  }

  function showError(error) {
    const main = $("main");
    main.classList.remove("is-loading");
    main.classList.add("has-error");
    document.querySelector(".filter-bar").hidden = true;
    main.setAttribute("aria-busy", "false");
    const fromDisk = window.location.protocol === "file:";
    $("error-slot").replaceChildren(
      h("div", { class: "notice", role: "alert" },
        h("h2", { text: t("The dashboard data couldn't be loaded") }),
        h("p", {
          text: fromDisk
            ? t("Browsers block data requests from pages opened straight from disk. Serve the folder instead: run python -m http.server in dashboard/ and open http://localhost:8000.")
            : t("The JSON files the warehouse exports are missing or unreadable. Try reloading in a minute; if it persists, the latest CI run may have failed."),
        }),
        h("p", {}, h("small", { text: t("Details: {error}", { error: error && error.message ? error.message : error }) }))));
    $("build-line").replaceChildren(h("span", { text: t("Build info unavailable.") }));
  }

  // ------------------------------------------------------------------ theme
  function effectiveTheme() {
    const explicit = document.documentElement.getAttribute("data-theme");
    if (explicit === "light" || explicit === "dark") return explicit;
    return darkQuery.matches ? "dark" : "light";
  }

  function syncThemeButton() {
    const label = effectiveTheme() === "dark" ? t("Switch to light theme") : t("Switch to dark theme");
    $("theme-toggle").setAttribute("aria-label", label);
    $("theme-toggle").setAttribute("title", label);
  }

  function setupTheme() {
    syncThemeButton();
    $("theme-toggle").addEventListener("click", () => {
      const next = effectiveTheme() === "dark" ? "light" : "dark";
      const apply = () => {
        document.documentElement.setAttribute("data-theme", next);
        syncThemeButton();
        if (state.data) renderMonthly();
      };
      try { localStorage.setItem(THEME_KEY, next); } catch (e) { /* not persisted; fine */ }
      if (document.startViewTransition && canAnimate()) document.startViewTransition(apply);
      else apply();
    });
    darkQuery.addEventListener("change", () => {
      syncThemeButton();
      if (state.data && !document.documentElement.hasAttribute("data-theme")) renderMonthly();
    });
  }

  // ------------------------------------------------------------------ header
  function renderBuildLine() {
    const meta = state.data.meta || {};
    const line = $("build-line");
    const parts = [];
    if (meta.demo === false) {
      parts.push(h("span", { class: "badge", text: t("Private report") }));
    } else if (meta.source === "sample") {
      parts.push(h("span", { class: "badge", text: t("Sample data") }));
      parts.push(h("span", { text: t("Computed locally from the synthetic CSVs; CI replaces it on the next push to main.") }));
    } else {
      parts.push(h("span", { class: "badge badge-live", text: t("Built by CI") }));
    }
    if (meta.generated_at) {
      const when = new Date(meta.generated_at);
      const text = Number.isNaN(when.getTime())
        ? meta.generated_at
        : `${dayLabel(when, "medium")}, ${when.toISOString().slice(11, 16)} UTC`;
      parts.push(h("span", {}, t("Last built"), " ", h("time", { datetime: meta.generated_at, text })));
    }
    const repoUrl = meta.repository ? `https://github.com/${meta.repository}` : REPO_URL;
    if (meta.git_sha) {
      parts.push(h("span", {}, t("Commit"), " ",
        h("a", { href: `${repoUrl}/commit/${encodeURIComponent(meta.git_sha)}` }, h("code", { text: String(meta.git_sha).slice(0, 7) }))));
    }
    if (meta.run_url && /^https:\/\/github\.com\//.test(meta.run_url)) {
      parts.push(h("a", { href: meta.run_url, text: t("CI run") }));
    }
    line.replaceChildren(...parts);
  }

  /** The page is written for the public demo; a real shop gets its own name and wording. */
  function renderIdentity() {
    const meta = state.data.meta || {};
    if (meta.currency) setCurrency(meta.currency);
    if (meta.demo !== false) return;
    const day = (iso) => dayLabel(new Date(`${iso}T00:00:00Z`), "long");
    const shop = meta.business;
    document.title = t("{shop} · Sales Dashboard", { shop });
    $("quality").closest("section").hidden = true; // about the demo's raw extract; a shop gets an import report
    $("brand-name").textContent = shop;
    $("page-heading").textContent = t("{shop} sales dashboard", { shop });
    $("subtitle").textContent = t("Sales from {start} to {end}.", { start: day(meta.period_start), end: day(meta.period_end) });
    $("footer").replaceChildren(h("p", { text: t("Private sales report for {shop}. Share it only with people who should see these figures.", { shop }) }));
  }

  /** The web app serves a shop's page at /shops/<id>/dashboard/; "../" leads nowhere from the public demo or a plain folder. */
  function renderBackLink() {
    if ((state.data.meta || {}).demo !== false || !/\/shops\/[0-9a-f-]{36}\/dashboard\/$/.test(window.location.pathname)) return;
    $("page-heading").before(h("a", { class: "back", href: "../" }, h("span", { "aria-hidden": "true", text: "←" }), t("Back to the shop")));
  }

  // ------------------------------------------------------------------ filters
  function setupFilters() {
    const years = (state.data.summary.years || []).map(String);
    const group = $("year-filter");
    const options = [ALL, ...years];
    const fromHash = new URLSearchParams(window.location.hash.slice(1)).get("year");
    if (fromHash && options.includes(fromHash)) state.year = fromHash;

    group.replaceChildren(...options.map((value) =>
      h("button", { type: "button", role: "radio", "data-year": value, text: value === ALL ? t("All") : value })));
    const buttons = Array.from(group.querySelectorAll("button"));
    const select = (value, focus) => {
      state.year = value;
      buttons.forEach((b) => {
        const on = b.dataset.year === value;
        b.setAttribute("aria-checked", String(on));
        b.tabIndex = on ? 0 : -1;
        if (on && focus) b.focus();
      });
      moveThumb(group);
      try { history.replaceState(null, "", value === ALL ? window.location.pathname + window.location.search : `#year=${value}`); } catch (e) { /* ignore */ }
      renderFiltered();
    };
    buttons.forEach((b, i) => {
      b.addEventListener("click", () => select(b.dataset.year, false));
      b.addEventListener("keydown", (e) => {
        const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
        if (!step) return;
        e.preventDefault();
        select(buttons[(i + step + buttons.length) % buttons.length].dataset.year, true);
      });
    });
    buttons.forEach((b) => {
      const on = b.dataset.year === state.year;
      b.setAttribute("aria-checked", String(on));
      b.tabIndex = on ? 0 : -1;
    });

    const metricButtons = Array.from($("metric-toggle").querySelectorAll("button"));
    metricButtons.forEach((b) => b.addEventListener("click", () => {
      state.metric = b.dataset.metric;
      metricButtons.forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      moveThumb($("metric-toggle"));
      renderMonthly();
      drawChartIn();
    }));
  }

  /** The year before the selected one, if both are full years and so fair to compare. */
  function comparableYear() {
    if (state.year === ALL) return null;
    const { complete_years: complete, periods } = state.data.summary;
    const previous = Number(state.year) - 1;
    if (!periods[String(previous)]) return null;
    return !complete || (complete.includes(previous) && complete.includes(previous + 1)) ? String(previous) : null;
  }

  function periodLabel() {
    if (state.year !== ALL) return state.year;
    const years = state.data.summary.years || [];
    return years.length > 1 ? `${years[0]}–${years[years.length - 1]}` : String(years[0] || t("all time"));
  }

  // ------------------------------------------------------------------ KPIs
  function delta(current, previous, { kind = "relative", upIsGood = true, neutral = false } = {}) {
    if (current === null || current === undefined || previous === null || previous === undefined) return null;
    const change = kind === "relative" ? (previous === 0 ? null : (current - previous) / previous) : current - previous;
    if (change === null) return null;
    const direction = Math.abs(change) < 0.0005 ? "flat" : change > 0 ? "up" : "down";
    const tone = neutral || direction === "flat" ? "flat" : (direction === "up") === upIsGood ? "good" : "bad";
    const text = kind === "relative" ? signedPct(change) : pts(change);
    const words = direction === "flat" ? t("unchanged") : t(direction === "up" ? "up {n}" : "down {n}", { n: text.replace(/^[+-]/, "") });
    return { direction, tone, text, words };
  }

  function kpiCard({ id, label, num, format, title, foot, change, compareYear }) {
    const footer = h("div", { class: "kpi-foot" });
    if (change) {
      footer.append(
        h("span", { class: `delta ${change.tone}`, "aria-hidden": "true" }, arrowIcon(change.direction), change.text),
        h("span", { "aria-hidden": "true", text: t("vs {year}", { year: compareYear }) }),
        h("span", { class: "sr-only", text: t("{change} versus {year}.", { change: change.words, year: compareYear }) }));
    }
    if (foot) footer.append(h("span", { text: foot }));
    return h("article", { class: "kpi" },
      h("h3", { class: "kpi-label", style: "margin:0", text: label }),
      h("p", { class: "kpi-value", style: "margin:0", title: title || null }, countUp(id, num, format)),
      footer);
  }

  function renderKpis() {
    const summary = state.data.summary;
    const k = summary.periods[state.year];
    if (!k) return;
    const prevYear = comparableYear();
    const p = prevYear ? summary.periods[prevYear] : null;
    const d = (key, opts) => (p ? delta(k[key], p[key], opts) : null);
    const cards = [
      { label: t("Revenue, {period}", { period: periodLabel() }), id: "revenue", num: k.revenue, format: usd, title: usd2(k.revenue),
        change: d("revenue"), foot: t("{n} units sold", { n: int(k.units_sold) }) },
      { label: t("Gross margin"), id: "margin", num: k.margin_pct, format: pct, change: d("margin_pct", { kind: "points" }),
        foot: t("{amount} gross profit", { amount: usdCompact(k.gross_margin) }) },
      { label: t("Completed orders"), id: "orders", num: k.completed_orders, format: int, change: d("completed_orders"),
        foot: t("of {n} placed", { n: int(k.total_orders) }) },
      { label: t("Average order value"), id: "aov", num: k.avg_order_value, format: usd2, change: d("avg_order_value") },
      { label: t("Return rate"), id: "returns", num: k.returned_rate, format: pct, change: d("returned_rate", { kind: "points", upIsGood: false }),
        foot: t("{n} orders returned", { n: int(k.returned_orders) }) },
      { label: t("Walk-in share"), id: "walkin", num: k.walk_in_share, format: pct, change: d("walk_in_share", { kind: "points", neutral: true }),
        foot: t("orders with no account") },
    ];
    const yoy = summary.yoy;
    if (yoy) {
      cards.push({
        label: t("Growth, {current} vs {previous}", { current: yoy.current_year, previous: yoy.previous_year }),
        id: "growth", num: yoy.revenue_growth, format: signedPct,
        foot: t("Orders\u00a0{orders} · AOV\u00a0{aov}", { orders: signedPct(yoy.orders_growth), aov: signedPct(yoy.aov_growth) }),
      });
    }
    if (!yoy) {
      cards.push({ id: "profit", label: t("Gross profit"), num: k.gross_margin, format: usdCompact, change: d("gross_margin"),
        foot: t("on products with a known cost") });
    }
    const [hero, ...rest] = cards.map((c) => kpiCard({ ...c, compareYear: prevYear }));
    $("hero-kpi").replaceChildren(hero);
    $("kpis").replaceChildren(...rest);
  }

  // ------------------------------------------------------------------ hero chart
  /** Every month's revenue in one line, with the selected year highlighted. */
  function renderHeroChart() {
    const box = $("hero-chart");
    const months = state.data.monthly.months || [];
    const w = box.clientWidth, hgt = box.clientHeight;
    box.hidden = months.length < 2;
    if (months.length < 2 || !w) return;
    const top = 26, bottom = 26, side = 8;
    const max = Math.max(...months.map((m) => m.revenue || 0)) || 1;
    const x = (i) => side + (i * (w - 2 * side)) / (months.length - 1);
    const y = (v) => hgt - bottom - ((v || 0) / max) * (hgt - top - bottom);
    const line = (idx) => idx.map((i, n) => `${n ? "L" : "M"}${x(i).toFixed(1)},${y(months[i].revenue).toFixed(1)}`).join("");
    const all = months.map((_, i) => i);
    const on = state.year === ALL ? all : all.filter((i) => String(months[i].year) === state.year);
    const first = on[0], last = on[on.length - 1];
    const peak = on.reduce((best, i) => (months[i].revenue > months[best].revenue ? i : best), first);
    const base = hgt - bottom;
    const peakAnchor = x(peak) > w - 90 ? "end" : x(peak) < 90 ? "start" : "middle";
    const text = (attrs, value) => s("text", attrs, document.createTextNode(value));

    const cursorLine = s("line", { y1: top, y2: base, stroke: "var(--hero-ink-2)", "stroke-width": "1" });
    const cursorDot = s("circle", { r: "5", fill: "var(--hero-line)", stroke: "var(--hero)", "stroke-width": "2" });
    const cursor = s("g", { class: "hero-cursor" }, cursorLine, cursorDot);
    const svg = s("svg", { viewBox: `0 0 ${w} ${hgt}`, role: "img",
      "aria-label": t("Monthly revenue, {start} to {end}. Peak {amount} in {month}. The monthly table below lists every value.", {
        start: monthLabel(months[first].month), end: monthLabel(months[last].month), amount: usd(months[peak].revenue), month: monthLabel(months[peak].month) }) },
      s("defs", {}, s("linearGradient", { id: "hero-fill", x1: "0", y1: "0", x2: "0", y2: "1" },
        s("stop", { offset: "0", "stop-color": "var(--hero-line)", "stop-opacity": "0.32" }),
        s("stop", { offset: "1", "stop-color": "var(--hero-line)", "stop-opacity": "0" }))),
      s("line", { x1: side, x2: w - side, y1: base, y2: base, stroke: "var(--hero-prior)", "stroke-width": "1" }),
      s("g", { class: "hero-plot" },
        s("path", { d: line(all), fill: "none", stroke: "var(--hero-prior)", "stroke-width": "2", "stroke-linejoin": "round" }),
        s("path", { d: `${line(on)}L${x(last)},${base}L${x(first)},${base}Z`, fill: "url(#hero-fill)" }),
        s("path", { d: line(on), fill: "none", stroke: "var(--hero-line)", "stroke-width": "2.5", "stroke-linejoin": "round", "stroke-linecap": "round" }),
        s("circle", { cx: x(peak), cy: y(months[peak].revenue), r: "4.5", fill: "var(--hero-line)", stroke: "var(--hero)", "stroke-width": "2" }),
        text({ class: "peak", x: x(peak), y: y(months[peak].revenue) - 12, "text-anchor": peakAnchor }, t("{amount} in {month}", { amount: usdCompact(months[peak].revenue), month: monthLabel(months[peak].month) }))),
      reducedMotion ? null : s("circle", { class: "hero-pulse", cx: x(peak), cy: y(months[peak].revenue), r: "4.5", fill: "var(--hero-line)", opacity: "0" }),
      text({ x: side, y: hgt - 6 }, monthLabel(months[0].month)),
      text({ x: w - side, y: hgt - 6, "text-anchor": "end" }, monthLabel(months[months.length - 1].month)),
      cursor);
    // Shown by the first move, not by :hover: scrolling can bring the chart under a mouse that rests.
    svg.addEventListener("pointermove", (e) => {
      cursor.classList.add("on");
      const rect = svg.getBoundingClientRect();
      const i = Math.min(months.length - 1, Math.max(0, Math.round(((e.clientX - rect.left - side) / (w - 2 * side)) * (months.length - 1))));
      cursorLine.setAttribute("x1", x(i));
      cursorLine.setAttribute("x2", x(i));
      cursorDot.setAttribute("cx", x(i));
      cursorDot.setAttribute("cy", y(months[i].revenue));
      showTip([usd(months[i].revenue), monthLabel(months[i].month), t("{n} completed orders", { n: int(months[i].completed_orders) })], e.clientX, e.clientY);
    });
    svg.addEventListener("pointerleave", () => { cursor.classList.remove("on"); hideTip(); });
    box.replaceChildren(svg);
  }

  // ------------------------------------------------------------------ monthly chart
  /** Draws the lines from left to right: datasets are clipped to chart.$drawn (0..1). */
  const drawIn = {
    id: "drawIn",
    beforeDatasetsDraw(chart) {
      const { ctx, chartArea: a } = chart;
      const drawn = chart.$drawn ?? 1;
      ctx.save();
      if (drawn < 1) {
        ctx.beginPath();
        ctx.rect(a.left - 8, 0, (a.right - a.left + 16) * drawn, chart.height);
        ctx.clip();
      }
    },
    afterDatasetsDraw(chart) { chart.ctx.restore(); },
  };

  function drawChartIn() {
    const chart = state.chart;
    if (!chart || !canAnimate()) return;
    tween((p) => {
      if (state.chart !== chart) return; // replaced meanwhile
      chart.$drawn = p;
      chart.draw();
    }, 1100);
  }

  const endLabels = {
    id: "endLabels",
    afterDatasetsDraw(chart) {
      if ((chart.$drawn ?? 1) < 0.98) return;
      const points = chart.data.datasets.map((ds, i) => {
        const meta = chart.getDatasetMeta(i);
        const last = meta.data[ds.lastIndex];
        return last && !meta.hidden ? { label: ds.label, x: last.x, y: last.y, alpha: ds.labelAlpha } : null;
      }).filter(Boolean);
      // Converging lines: skip the end labels rather than nudging them off their lines.
      for (let i = 0; i < points.length; i++) {
        for (let j = i + 1; j < points.length; j++) if (Math.abs(points[i].y - points[j].y) < 14) return;
      }
      const { ctx } = chart;
      ctx.save();
      ctx.font = `600 12px ${cssVar("--font") || "system-ui"}`;
      ctx.fillStyle = cssVar("--ink-2");
      ctx.textBaseline = "middle";
      for (const p of points) {
        ctx.globalAlpha = p.alpha;
        ctx.fillText(p.label, p.x + 9, p.y);
      }
      ctx.restore();
    },
  };

  function monthlySeries() {
    const months = state.data.monthly.months || [];
    const years = Array.from(new Set(months.map((m) => m.year))).sort();
    const labels = [];
    months.forEach((m) => { if (!labels[m.month_num - 1]) labels[m.month_num - 1] = LANG === "so" ? MONTHS_SO_SHORT[m.month_num - 1] : m.label; });
    const series = years.map((year) => {
      const values = new Array(12).fill(null);
      months.filter((m) => m.year === year).forEach((m) => { values[m.month_num - 1] = m[state.metric]; });
      return { year, values };
    });
    return { labels, series, years };
  }

  function renderMonthly() {
    const metric = METRICS[state.metric];
    $("monthly-metric-name").textContent = metric.name;
    $("monthly-sub").textContent = metric.sub;
    const { labels, series, years } = monthlySeries();
    const latest = years[years.length - 1];
    $("monthly-years").textContent = years.slice().reverse().join(` ${t("vs")} `);
    const accent = cssVar("--accent");
    const prior = cssVar("--prior");
    const surface = cssVar("--surface");

    $("monthly-legend").replaceChildren(...series.slice().reverse().map(({ year }) =>
      h("li", {}, h("span", { class: "key-line", style: `color:${year === latest ? accent : prior}` }), String(year))));

    const totals = series.map(({ year, values }) => t("{year}: {n} months", { year, n: values.filter((v) => v !== null).length })).join(", ");
    $("monthly-chart").setAttribute("aria-label",
      t("Line chart of monthly {metric} for {years} ({totals}). The table below lists every value.", { metric: metric.name, years: years.join(` ${t("and")} `), totals }));

    if (typeof window.Chart === "undefined") {
      const box = $("monthly-chart").parentElement;
      box.style.height = "auto";
      box.replaceChildren(h("p", { class: "chart-fallback", text: t("The charting library couldn't be loaded, so the monthly figures are shown as a table instead.") }));
      document.querySelector("details.table-view").open = true;
      return;
    }

    const datasets = series.map(({ year, values }) => {
      const isLatest = year === latest;
      const dim = state.year !== ALL && String(year) !== state.year;
      const colour = isLatest ? accent : prior;
      const alpha = dim ? 0.3 : 1;
      const lastIndex = values.reduce((last, v, i) => (v === null ? last : i), 0);
      return {
        label: String(year),
        data: values,
        lastIndex,
        borderColor: withAlpha(colour, alpha),
        pointBackgroundColor: withAlpha(colour, alpha),
        backgroundColor: ({ chart }) => areaFill(chart, colour, dim ? 0.05 : 0.2),
        fill: isLatest && metric.zero ? "start" : false, // no area on a cut-off axis
        borderWidth: isLatest ? 2.5 : 2,
        borderCapStyle: "round",
        borderJoinStyle: "round",
        tension: 0,
        pointRadius: values.map((_, i) => (i === lastIndex ? 4 : 0)),
        pointHoverRadius: 5,
        pointBorderColor: surface,
        pointBorderWidth: 2,
        pointHoverBorderWidth: 2,
        pointHitRadius: 12,
        labelAlpha: alpha,
        order: isLatest ? 0 : 1,
      };
    });

    if (state.chart) state.chart.destroy();
    window.Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
    state.chart = new window.Chart($("monthly-chart"), {
      type: "line",
      data: { labels, datasets },
      plugins: [drawIn, endLabels],
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false, // drawChartIn() animates instead
        interaction: { mode: "index", intersect: false },
        layout: { padding: { top: 8, right: 40 } },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: surface,
            titleColor: cssVar("--ink"),
            bodyColor: cssVar("--ink-2"),
            footerColor: cssVar("--muted"),
            borderColor: cssVar("--axis"),
            borderWidth: 1,
            padding: 10,
            boxWidth: 14,
            boxHeight: 2,
            boxPadding: 4,
            itemSort: (a, b) => Number(b.dataset.label) - Number(a.dataset.label),
            callbacks: {
              label: (ctx) => ` ${metric.value(ctx.parsed.y)}  ${ctx.dataset.label}`,
              labelColor: (ctx) => ({ borderColor: ctx.dataset.borderColor, backgroundColor: ctx.dataset.borderColor }),
              footer: (items) => {
                if (items.length < 2) return "";
                const byYear = Object.fromEntries(items.map((it) => [it.dataset.label, it.parsed.y]));
                const cur = byYear[String(latest)];
                const prev = byYear[String(latest - 1)];
                if (cur == null || prev == null) return "";
                return state.metric === "margin_pct" ? t("Change: {n}", { n: pts(cur - prev) }) : prev ? t("Change: {n}", { n: signedPct((cur - prev) / prev) }) : "";
              },
            },
          },
        },
        scales: {
          x: {
            grid: { display: false },
            border: { color: cssVar("--axis") },
            ticks: { color: cssVar("--muted"), maxRotation: 0, autoSkipPadding: 8 },
          },
          y: {
            beginAtZero: metric.zero,
            grid: { color: cssVar("--grid"), drawTicks: false },
            border: { display: false },
            ticks: { color: cssVar("--muted"), padding: 8, maxTicksLimit: 5, callback: (v) => metric.axis(v) },
          },
        },
      },
    });
  }

  /** Vertical gradient from the line's colour down to nothing at the axis. */
  function areaFill(chart, colour, alpha) {
    if (!chart.chartArea) return "transparent";
    const gradient = chart.ctx.createLinearGradient(0, chart.chartArea.top, 0, chart.chartArea.bottom);
    gradient.addColorStop(0, withAlpha(colour, alpha));
    gradient.addColorStop(1, withAlpha(colour, 0));
    return gradient;
  }

  /** Apply an alpha to a #rrggbb colour (Chart.js needs a concrete colour, not a CSS var). */
  function withAlpha(hex, alpha) {
    if (alpha >= 1 || !/^#[0-9a-f]{6}$/i.test(hex)) return hex;
    const n = parseInt(hex.slice(1), 16);
    return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
  }

  function renderMonthlyTable() {
    const months = state.data.monthly.months || [];
    const cols = [
      [t("Month"), (m) => monthLabel(m.month), false],
      [t("Revenue"), (m) => usd2(m.revenue), true],
      [t("Gross margin"), (m) => usd2(m.gross_margin), true],
      [t("Margin %"), (m) => pct(m.margin_pct), true],
      [t("Orders"), (m) => int(m.completed_orders), true],
      [t("AOV"), (m) => usd2(m.avg_order_value), true],
    ];
    $("monthly-table").replaceChildren(h("table", { class: "compact" },
      h("caption", { class: "sr-only", text: t("Monthly revenue, margin and completed orders") }),
      h("thead", {}, h("tr", {}, cols.map(([name, , num]) => h("th", { scope: "col", class: num ? "num" : null, text: name })))),
      h("tbody", {}, months.map((m) => h("tr", {}, cols.map(([, get, num], i) =>
        i === 0 ? h("th", { scope: "row", style: "font-weight:500", text: get(m) }) : h("td", { class: num ? "num" : null, text: get(m) })))))));
  }

  // ------------------------------------------------------------------ stores
  const STORE_COLUMNS = [
    { key: "store_name", label: t("Store"), type: "text" },
    { key: "revenue", label: t("Revenue"), type: "num" },
    { key: "margin_pct", label: t("Margin"), type: "num" },
    { key: "avg_order_value", label: t("AOV"), type: "num", title: t("Average order value"), cls: "col-hide-sm" },
    { key: "completed_orders", label: t("Orders"), type: "num", cls: "col-hide-sm" },
    { key: "returned_rate", label: t("Returns"), type: "num", title: t("Return rate: returned / (completed + returned) orders"), cls: "col-hide-xs" },
    { key: "trend", label: t("Trend"), type: "none" },
  ];

  function sparkline(values, months, year) {
    const w = 104, hgt = 30, pad = 3;
    const nums = values.map((v) => (v == null ? 0 : v));
    const min = Math.min(...nums), max = Math.max(...nums);
    const span = max - min || 1;
    const x = (i) => pad + (i * (w - 2 * pad)) / Math.max(1, nums.length - 1);
    const y = (v) => hgt - pad - ((v - min) / span) * (hgt - 2 * pad);
    const path = (idx) => idx.map((i, n) => `${n ? "L" : "M"}${x(i).toFixed(1)},${y(nums[i]).toFixed(1)}`).join("");
    const all = nums.map((_, i) => i);
    const highlighted = year === ALL ? all : all.filter((i) => (months[i] || "").startsWith(year));
    const lastIdx = highlighted[highlighted.length - 1];
    const peak = nums.indexOf(max);
    const label = t("Monthly revenue {start} to {end}: from {first} to {last}, peak {amount} in {month}", {
      start: monthLabel(months[0]), end: monthLabel(months[months.length - 1]),
      first: usd(nums[0]), last: usd(nums[nums.length - 1]), amount: usd(max), month: monthLabel(months[peak]) });
    return s("svg", { class: "spark", width: w, height: hgt, viewBox: `0 0 ${w} ${hgt}`, role: "img", "aria-label": label },
      s("title", {}, document.createTextNode(label)),
      year === ALL ? null : s("path", { d: path(all), fill: "none", style: "stroke:var(--prior)", "stroke-width": "1.25", "vector-effect": "non-scaling-stroke", "stroke-linejoin": "round", "stroke-linecap": "round", opacity: "0.7" }),
      highlighted.length ? s("path", { d: path(highlighted), fill: "none", style: "stroke:var(--accent)", "stroke-width": "2", "vector-effect": "non-scaling-stroke", "stroke-linejoin": "round", "stroke-linecap": "round" }) : null,
      lastIdx !== undefined ? s("circle", { cx: x(lastIdx), cy: y(nums[lastIdx]), r: "2.75", style: "fill:var(--accent);stroke:var(--surface)", "stroke-width": "1.5" }) : null);
  }

  function renderStores({ sorting = false } = {}) {
    const { stores = [], months = [] } = state.data.stores;
    const rows = stores
      .map((store) => ({ ...store, ...(store.periods[state.year] || {}) }))
      .filter((r) => r.revenue !== undefined);
    const byRevenue = rows.slice().sort((a, b) => (b.revenue || 0) - (a.revenue || 0));
    const rank = new Map(byRevenue.map((r, i) => [r.store_key, i + 1]));
    const maxRevenue = byRevenue.length ? byRevenue[0].revenue || 1 : 1;

    const { key, dir } = state.sort;
    const sign = dir === "asc" ? 1 : -1;
    rows.sort((a, b) => {
      const av = a[key], bv = b[key];
      if (key === "store_name") return sign * String(av).localeCompare(String(bv));
      return sign * ((av ?? -Infinity) - (bv ?? -Infinity));
    });

    const table = $("stores-table");
    table.tHead.replaceChildren(h("tr", {}, STORE_COLUMNS.map((col) => {
      const active = col.key === key;
      const th = h("th", {
        scope: "col",
        class: [col.type === "num" ? "num" : "", col.cls || ""].join(" ").trim() || null,
        "aria-sort": active ? (dir === "asc" ? "ascending" : "descending") : null,
        title: col.title || null,
      });
      if (col.type === "none") { th.textContent = col.label; th.style.textAlign = "right"; return th; }
      const arrow = s("svg", { class: "arrow", viewBox: "0 0 10 10", "aria-hidden": "true" },
        s("path", { d: active && dir === "asc" ? "M5 2 9 7H1z" : "M5 8 1 3h8z", fill: "currentColor" }));
      th.append(h("button", {
        type: "button", class: "sort-btn",
        onclick: () => {
          state.sort = active ? { key, dir: dir === "asc" ? "desc" : "asc" } : { key: col.key, dir: col.type === "text" ? "asc" : "desc" };
          renderStores({ sorting: true });
          table.tHead.querySelector(`[data-key="${col.key}"]`)?.focus();
        },
        "data-key": col.key,
      }, col.label, arrow));
      return th;
    })));

    const body = table.tBodies[0];
    const before = new Map(Array.from(body.rows, (row) => [row.dataset.store, row.getBoundingClientRect().top]));
    body.classList.toggle("draw", !sorting);
    body.replaceChildren(...rows.map((r, i) => h("tr", { "data-store": r.store_key, style: `--i:${i}` },
      h("th", { scope: "row" }, h("div", { class: "store-cell" },
        h("span", { class: "rank", title: t("Revenue rank"), text: String(rank.get(r.store_key)) }),
        h("span", { class: "store-name" }, r.store_name.replace(/^Dukaan\s+/, ""),
          h("span", { class: "store-meta", text: [r.city, r.store_type === "Shop" ? t("Shop") : r.store_type].filter(Boolean).join(" · ") })))),
      h("td", { class: "num" }, h("span", { class: "rev-cell" },
        h("span", { text: usd(r.revenue) }),
        h("span", { class: "rev-bar", style: `width:${Math.max(2, Math.round((r.revenue / maxRevenue) * 64))}px`, "aria-hidden": "true" }))),
      h("td", { class: "num", text: pct(r.margin_pct) }),
      h("td", { class: "num col-hide-sm", text: usd2(r.avg_order_value) }),
      h("td", { class: "num col-hide-sm", text: int(r.completed_orders) }),
      h("td", { class: "num col-hide-xs", text: pct(r.returned_rate) }),
      h("td", {}, sparkline(r.sparkline || [], months, state.year)))));

    // Slide rows from their old position to the new one.
    if (!canAnimate()) return;
    for (const row of body.rows) {
      const shift = before.has(row.dataset.store) ? before.get(row.dataset.store) - row.getBoundingClientRect().top : 0;
      if (shift) row.animate([{ transform: `translateY(${shift}px)` }, { transform: "none" }], { duration: 550, easing: "cubic-bezier(0.22, 1, 0.36, 1)" });
    }
  }

  // ------------------------------------------------------------------ categories
  const lastWidths = new Map(); // category -> bar width, so a year change grows from there

  function renderCategories() {
    const items = (state.data.categories.periods[state.year] || []).slice().sort((a, b) => (b.revenue || 0) - (a.revenue || 0));
    const max = items.length ? items[0].revenue || 1 : 1;
    $("categories").replaceChildren(...items.map((c, i) => {
      const unknown = c.category === "Unknown";
      const name = unknown ? t("Unknown product") : c.category === "Uncategorised" ? t("Uncategorised") : c.category;
      const share = pct(c.revenue_share);
      const lines = [name, t("{amount} revenue ({share} of total)", { amount: usd2(c.revenue), share }),
        unknown ? t("Margin unknown: product missing from the catalogue") : t("{n} gross margin", { n: pct(c.margin_pct) }),
        t("{n} units sold", { n: int(c.units_sold) })];
      const width = `calc((100% - 118px) * ${(c.revenue || 0) / max})`;
      const from = lastWidths.get(c.category) || "0px";
      lastWidths.set(c.category, width);
      const row = h("li", { class: "bar-row", style: `--i:${from === "0px" ? i : 0}` },
        h("div", { class: "bar-label", title: name }, name,
          h("span", { class: "store-meta", text: unknown ? t("margin n/a") : t("{n} margin", { n: pct(c.margin_pct) }) })),
        h("div", { class: "bar-track" },
          h("span", { class: `bar-fill${unknown ? " is-unknown" : ""}`, style: `--from:${from};width:${width}` }),
          h("span", { class: "bar-value" }, h("strong", { text: usdCompact(c.revenue) }), ` ${share}`)));
      attachTip(row, lines);
      return row;
    }));
  }

  // ------------------------------------------------------------------ channel x payment
  function paymentSlots() {
    const known = state.data.channels.payment_methods || [];
    const ordered = PAYMENT_ORDER.filter((p) => known.includes(p)).concat(known.filter((p) => !PAYMENT_ORDER.includes(p)));
    if (ordered.length <= 4) return ordered.map((id, i) => ({ id, slot: i + 1 }));
    // More methods than colours: the four biggest keep one each, the rest become "Other".
    const total = (id) => (state.data.channels.periods[ALL] || []).reduce((sum, c) => sum + (c.payment_method === id ? c.revenue || 0 : 0), 0);
    const biggest = ordered.slice().sort((a, b) => total(b) - total(a)).slice(0, 4);
    return ordered.filter((id) => biggest.includes(id)).map((id, i) => ({ id, slot: i + 1 })).concat({ id: OTHER, slot: null });
  }

  const OTHER = "other methods";
  const lastShares = new Map(); // channel|payment -> share, so a year change slides from there

  function renderMix() {
    const slots = paymentSlots();
    const colour = (slot) => (slot ? `var(--pay-${slot})` : "var(--unknown)");
    $("mix-legend").replaceChildren(...slots.map(({ id, slot }) =>
      h("li", {}, h("span", { class: "key-swatch", style: `background:${colour(slot)}` }), paymentName(id))));

    const cells = foldPayments(state.data.channels.periods[state.year] || [], slots);
    const total = cells.reduce((sum, c) => sum + (c.revenue || 0), 0) || 1;
    const channels = Array.from(new Set(cells.map((c) => c.channel))).map((channel) => {
      const parts = cells.filter((c) => c.channel === channel);
      return { channel, parts, revenue: parts.reduce((sum, c) => sum + (c.revenue || 0), 0) };
    }).sort((a, b) => b.revenue - a.revenue);

    $("mix").replaceChildren(...channels.map(({ channel, parts, revenue }, i) => {
      const seen = parts.some((p) => lastShares.has(`${channel}|${p.payment_method}`));
      const bar = h("div", { class: `mix-bar${seen ? "" : " first"}`, style: `--i:${i}` });
      slots.forEach(({ id, slot }) => {
        const part = parts.find((p) => p.payment_method === id);
        if (!part || !part.revenue) return;
        const share = part.revenue / (revenue || 1);
        const key = `${channel}|${id}`;
        const from = lastShares.has(key) ? `--from:${lastShares.get(key)};` : "";
        lastShares.set(key, share);
        const seg = h("div", { class: "mix-seg", "data-slot": slot || "x", style: `${from}flex:${share} 1 0;background:${colour(slot)}` },
          h("span", { class: "seg-label", "aria-hidden": "true", text: F.pct0.format(share) }));
        attachTip(seg, [`${paymentName(id)} · ${channelName(channel)}`, t("{amount} ({share} of channel revenue)", { amount: usd2(part.revenue), share: pct(share) }), t("{n} completed orders", { n: int(part.completed_orders) })]);
        bar.append(seg);
      });
      return h("div", { class: "mix-row" },
        h("div", { class: "mix-head" }, h("strong", { text: channelName(channel) }),
          h("span", { text: t("{amount} · {share} of revenue", { amount: usdCompact(revenue), share: pct(revenue / total) }) })),
        bar);
    }));
    requestAnimationFrame(fitSegmentLabels);
    setTimeout(fitSegmentLabels, MOTION_MS); // again once the segments have settled
  }

  /** Adds up, per channel, the payment methods that have no colour of their own. */
  function foldPayments(cells, slots) {
    const named = new Set(slots.map((slot) => slot.id));
    const kept = cells.filter((c) => named.has(c.payment_method));
    const folded = new Map();
    cells.filter((c) => !named.has(c.payment_method)).forEach((c) => {
      const sum = folded.get(c.channel) || { channel: c.channel, payment_method: OTHER, revenue: 0, completed_orders: 0 };
      sum.revenue += c.revenue || 0;
      sum.completed_orders += c.completed_orders || 0;
      folded.set(c.channel, sum);
    });
    return kept.concat(Array.from(folded.values()));
  }

  /** A segment label that doesn't fit with padding is hidden; the tooltip and legend carry it. */
  function fitSegmentLabels() {
    document.querySelectorAll(".mix-seg").forEach((seg) => {
      const label = seg.querySelector(".seg-label");
      if (!label) return;
      label.style.visibility = "visible";
      if (label.offsetWidth + 10 > seg.clientWidth) label.style.visibility = "hidden";
    });
  }

  // ------------------------------------------------------------------ quality
  function renderQuality() {
    shownNumbers.forEach((_, key) => { if (key.startsWith("quality ")) shownNumbers.delete(key); }); // count from 0 each time
    const q = state.data.quality || {};
    const share = (n, d) => (d ? pct(n / d) : dash);
    const tiles = [];
    if (q.duplicate_customers_removed) {
      const rule = q.duplicate_customers_removed;
      tiles.push({ count: rule.count, label: t("duplicate customer rows removed"),
        detail: t("{raw} raw rows became {clean} unique customers.", { raw: int(rule.raw_rows), clean: int(rule.clean_rows) }), model: "stg_customers" });
    }
    if (q.resent_orders_collapsed) {
      const rule = q.resent_orders_collapsed;
      tiles.push({ count: rule.count, label: t("re-sent orders collapsed"),
        detail: t("{raw} raw rows became {clean} orders; the latest version of each wins.", { raw: int(rule.raw_rows), clean: int(rule.clean_rows) }), model: "stg_orders" });
    }
    if (q.walk_in_orders) {
      const rule = q.walk_in_orders;
      tiles.push({ count: rule.count, label: t("walk-in orders"),
        detail: t("{share} of orders have no customer; they map to the Walk-in member (customer_key = -1).", { share: pct(rule.share) }), model: "dim_customer" });
    }
    if (q.orphan_product_lines) {
      const rule = q.orphan_product_lines;
      tiles.push({ count: rule.count, label: t("order lines with an unknown product"),
        detail: t("{n} product ids missing from the catalogue. {amount} of revenue kept under Unknown product, with margin left null.", { n: int(rule.product_ids), amount: usd2(rule.revenue) }), model: "fct_sales" });
    }
    if (q.blank_discounts_zeroed) {
      const rule = q.blank_discounts_zeroed;
      const lines = q.orphan_product_lines ? q.orphan_product_lines.order_lines : null;
      tiles.push({ count: rule.count, label: t("blank discounts read as $0"),
        detail: lines ? t("{share} of order lines had no discount value.", { share: share(rule.count, lines) }) : t("Empty discount fields mean no discount."), model: "stg_order_items" });
    }
    if (q.emails_normalised) {
      const rule = q.emails_normalised;
      tiles.push({ count: rule.count, label: t("emails trimmed and lower-cased"),
        detail: t("Plus {n} blank emails stored as null.", { n: int(rule.blank_to_null) }), model: "stg_customers" });
    }
    $("quality").replaceChildren(...tiles.map((tile) => h("article", { class: "q-tile" },
      h("p", { class: "q-value", style: "margin:0" }, countUp(`quality ${tile.label}`, tile.count, int)),
      h("h3", { class: "q-label", style: "margin:0", text: tile.label }),
      h("p", { class: "q-detail", text: tile.detail }),
      h("p", { class: "q-model", style: "margin-bottom:0" }, t("Fixed in"), " ", h("code", { text: tile.model })))));
  }

  // ------------------------------------------------------------------ orchestration
  function renderFiltered() {
    const previous = comparableYear();
    $("filter-note").textContent = state.year === ALL
      ? t("Revenue counts completed orders only. Amounts in {currency}.", { currency: (state.data.meta || {}).currency || "USD" })
      : t(previous ? "Showing {year}, compared with {previous}. Revenue counts completed orders only." : "Showing {year}. Revenue counts completed orders only.", { year: state.year, previous });
    renderKpis();
    renderHeroChart();
    renderMonthly();
    renderStores();
    renderCategories();
    renderMix();
  }

  async function init() {
    if (!reducedMotion) document.documentElement.classList.add("motion");
    translatePage();
    setupTheme();
    try {
      const values = await Promise.all(DATA_FILES.map(loadJSON));
      state.data = Object.fromEntries(DATA_FILES.map((name, i) => [name, values[i]]));
      renderIdentity();
      setupLanguageSwitch();
      renderBackLink();
      setupFilters();
      renderBuildLine();
      renderMonthlyTable();
      renderQuality();
      renderFiltered();
      moveThumbs();
      setupReveal();
    } catch (error) {
      console.error(error);
      showError(error);
      return;
    }
    const main = $("main");
    main.classList.remove("is-loading");
    main.setAttribute("aria-busy", "false");

    let resizeTimer;
    window.addEventListener("resize", () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => { fitSegmentLabels(); moveThumbs(); renderHeroChart(); }, 120);
    });
    if (document.fonts) document.fonts.ready.then(moveThumbs);
    window.addEventListener("scroll", hideTip, { passive: true });
  }

  init();
})();
