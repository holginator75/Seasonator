// Hilfsfunktionen der Oberfläche: Plotly-Farben passend zum Farbschema, Tabellensortierung.

function themeColors() {
  const css = getComputedStyle(document.documentElement);
  const v = (name) => css.getPropertyValue(name).trim();
  return {
    text: v("--text"),
    muted: v("--muted"),
    // In Diagrammen steht `border` für die Gitterlinien: bewusst zurückhaltender als Rahmen
    border: v("--chart-grid"),
    frame: v("--border"),
    surface: v("--surface-2"),
    accent: v("--accent"),
    accentSoft: v("--accent-soft"),
    pos: v("--pos"),
    neg: v("--neg"),
    warn: v("--warn"),
    // Reihenfarben für mehrere Linien (Stränge, Setups …), hell und dunkel abgestimmt
    series: Array.from({ length: 12 }, (_, i) => v(`--series-${i + 1}`)),
    sans: v("--font-sans"),
    serif: v("--font-serif"),
  };
}

// Farbe mit Deckkraft (für Flächen unter Linien): "#rrggbb" → "rgba(r,g,b,a)"
function withAlpha(hex, alpha) {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex || "");
  if (!m) return hex;
  const n = parseInt(m[1], 16);
  return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${alpha})`;
}

// Senkrechter Goldverlauf für Flächen unter Linien (zur Linie hin kräftiger)
function goldFade(c) {
  return { type: "vertical", colorscale: [[0, withAlpha(c.accent, 0.0)], [1, withAlpha(c.accent, 0.22)]] };
}

// Gestaltung der Achsen: feine Gitter, gedämpfte Beschriftung, keine harten Rahmen
function axisStyle(c, axis) {
  const merged = Object.assign({
    gridcolor: c.border,
    zerolinecolor: c.frame,
    zerolinewidth: 1,
    linecolor: c.frame,
    showline: false,
    tickfont: { color: c.muted, size: 11 },
    ticks: "",
    automargin: true,
  }, axis || {});
  if (merged.title) merged.title = Object.assign({ font: { color: c.muted, size: 11 } }, merged.title);
  return merged;
}

function plotLayout(extra) {
  const c = themeColors();
  const layout = Object.assign({
    paper_bgcolor: "rgba(0,0,0,0)",
    plot_bgcolor: "rgba(0,0,0,0)",
    font: { color: c.text, family: c.sans, size: 12 },
    margin: { l: 60, r: 20, t: 10, b: 40 },
    separators: ",.",  // deutsches Zahlenformat
    bargap: 0.28,
    hoverlabel: {
      bgcolor: c.surface,
      bordercolor: c.accent,
      font: { color: c.text, family: c.sans, size: 12 },
      align: "left",
    },
    legend: { font: { color: c.muted, size: 11 }, bgcolor: "rgba(0,0,0,0)" },
  }, extra || {});
  // Alle Achsen (auch yaxis2 …) bekommen den Grundstil; Angaben der Seite haben Vorrang
  for (const key of Object.keys(layout).concat(["xaxis", "yaxis"])) {
    if (/^[xy]axis\d*$/.test(key)) layout[key] = axisStyle(c, layout[key]);
  }
  return layout;
}

const plotConfig = { displayModeBar: false, responsive: true, locale: "de" };

// Grundeinstellungen für Lightweight Charts (Kursverläufe), passend zum Farbschema
function lwOptions(extra) {
  const c = themeColors();
  return Object.assign({
    layout: { background: { color: "transparent" }, textColor: c.muted, fontFamily: c.sans },
    grid: { vertLines: { color: c.border }, horzLines: { color: c.border } },
    rightPriceScale: { borderColor: c.frame },
    timeScale: { borderColor: c.frame },
    crosshair: { vertLine: { color: c.accentSoft, labelBackgroundColor: c.accent }, horzLine: { color: c.accentSoft, labelBackgroundColor: c.accent } },
  }, extra || {});
}

// Tabellen sortierbar machen: Klick auf Spaltenkopf (Zahlen und Datumsangaben im deutschen
// Format; leere Zellen „–“ stehen immer am Ende).
function parseCell(text) {
  const raw = text.trim();
  if (raw === "" || raw === "–") return null;
  const day = raw.match(/^(\d{2})\.(\d{2})\.(\d{4})/);
  if (day) return Number(day[3] + day[2] + day[1]);
  const t = raw.replace(/\./g, "").replace(",", ".").replace(/[%\s]|R$/g, "");
  return /^[-+]?\d*\.?\d+$/.test(t) ? parseFloat(t) : raw.toLowerCase();
}

document.addEventListener("click", (event) => {
  const th = event.target.closest("table.sortable thead tr:first-child th");
  if (!th) return;
  const table = th.closest("table");
  const index = Array.from(th.parentNode.children).indexOf(th);
  const asc = th.dataset.sort !== "asc";
  table.querySelectorAll("th").forEach((h) => delete h.dataset.sort);
  th.dataset.sort = asc ? "asc" : "desc";
  const body = table.tBodies[0];
  const rows = Array.from(body.rows);
  rows.sort((a, b) => {
    const x = parseCell(a.cells[index].textContent);
    const y = parseCell(b.cells[index].textContent);
    if (x === y) return 0;
    if (x === null) return 1;
    if (y === null) return -1;
    if (typeof x !== typeof y) return (typeof x === "number" ? -1 : 1) * (asc ? 1 : -1);
    return (x > y ? 1 : -1) * (asc ? 1 : -1);
  });
  rows.forEach((r) => body.appendChild(r));
});

// Filterzeile unter den Spaltenköpfen (table.filterable): Auswahlliste bei wenigen Werten,
// sonst Textfeld; bei Zahlen auch Vergleiche („>1“, „<=0“, „1..3“).
function cellMatches(text, filter) {
  const f = filter.trim();
  if (!f) return true;
  const value = parseCell(text);
  const range = f.match(/^(-?[\d.,]+)\s*\.\.\s*(-?[\d.,]+)$/);
  const cmp = f.match(/^(<=|>=|<|>|=)\s*(-?[\d.,]+)$/);
  if ((range || cmp) && typeof value !== "number") return false;
  if (range) return value >= parseCell(range[1]) && value <= parseCell(range[2]);
  if (cmp) {
    const n = parseCell(cmp[2]);
    return { "<": value < n, "<=": value <= n, ">": value > n, ">=": value >= n, "=": value === n }[cmp[1]];
  }
  return text.toLowerCase().includes(f.toLowerCase());
}

function setupFilters(table) {
  const head = table.tHead.rows[0];
  const body = table.tBodies[0];
  const row = table.tHead.insertRow();
  row.className = "filter-row";
  const inputs = Array.from(head.cells).map((th, i) => {
    const cell = document.createElement("th");
    row.appendChild(cell);
    const values = [...new Set(Array.from(body.rows, (r) => r.cells[i].textContent.trim()))];
    const numeric = values.some((v) => typeof parseCell(v) === "number");
    let input;
    if (!numeric && values.length <= 12 && values.length < body.rows.length) {
      input = document.createElement("select");
      input.add(new Option("alle", ""));
      values.sort().forEach((v) => input.add(new Option(v || "(leer)", v)));
    } else {
      input = document.createElement("input");
      input.type = "search";
      input.placeholder = numeric ? ">0" : "…";
    }
    input.setAttribute("aria-label", `Filter ${th.textContent.trim()}`);
    cell.appendChild(input);
    return input;
  });
  const apply = () => {
    let shown = 0;
    Array.from(body.rows).forEach((r) => {
      const ok = inputs.every((input, i) => input.tagName === "SELECT"
        ? !input.value || r.cells[i].textContent.trim() === input.value
        : cellMatches(r.cells[i].textContent, input.value));
      r.hidden = !ok;
      if (ok) shown++;
    });
    const count = table.dataset.count && document.getElementById(table.dataset.count);
    if (count) count.textContent = shown === body.rows.length ? `${shown} Einträge` : `${shown} von ${body.rows.length} Einträgen`;
  };
  inputs.forEach((input) => input.addEventListener("input", apply));
}

document.addEventListener("DOMContentLoaded", () => document.querySelectorAll("table.filterable").forEach(setupFilters));

// Zahnrad-Menü: Klick daneben oder Escape schließt es.
document.addEventListener("click", (event) => {
  document.querySelectorAll("details.menu[open]").forEach((menu) => {
    if (!menu.contains(event.target)) menu.removeAttribute("open");
  });
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  document.querySelectorAll("details.menu[open]").forEach((menu) => {
    menu.removeAttribute("open");
    menu.querySelector("summary")?.focus();
  });
});

// Reiter: <div data-tabs="tab" id="g"> mit Knöpfen [data-tab="x"]; Inhalte [data-panel-of="g"][data-panel="x"].
// data-tabs nennt den URL-Parameter, der die Auswahl festhält (leer = nicht in der URL).
function showTab(group, key) {
  group.querySelectorAll("[data-tab]").forEach((b) => {
    const on = b.dataset.tab === key;
    b.classList.toggle("on", on);
    b.setAttribute("aria-selected", on ? "true" : "false");
  });
  document.querySelectorAll(`[data-panel-of="${group.id}"]`).forEach((p) => {
    p.hidden = p.dataset.panel !== key;
  });
  const param = group.dataset.tabs;
  if (param) {
    const url = new URL(location.href);
    url.searchParams.set(param, key);
    history.replaceState(null, "", url);
  }
}
document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-tabs] [data-tab]");
  if (!button) return;
  event.preventDefault();
  showTab(button.closest("[data-tabs]"), button.dataset.tab);
});
// Sprungmarke in einem anfangs verborgenen Reiter: nach dem Laden dorthin scrollen.
window.addEventListener("load", () => {
  if (location.hash.length > 1) document.getElementById(location.hash.slice(1))?.scrollIntoView();
});

// Formulare mit längerer Wartezeit (z. B. Kurse laden): <form data-busy="Text"> sperrt den
// Absende-Knopf und zeigt den Text, bis die nächste Seite kommt.
document.addEventListener("submit", (event) => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement) || !form.dataset.busy || event.defaultPrevented) return;
  const button = form.querySelector('button[type="submit"]');
  if (!button) return;
  setTimeout(() => { button.disabled = true; button.textContent = form.dataset.busy; }, 0);
});
