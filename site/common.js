"use strict";

/* Shared helpers for every page of the dashboard. */
const BUYS = ["Eco", "Semi-eco", "Semi-buy", "Full buy"];
const $ = (id) => document.getElementById(id);
const pct = (a, b) => (b ? (100 * a) / b : null);
const fmtPct = (v) => (v == null ? "–" : `${v.toFixed(0)}%`);
const fmtInt = (v) => v.toLocaleString("en-US");
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

/* ---------- tooltip ---------- */
const tip = $("tooltip");
document.addEventListener("pointermove", (e) => {
  const el = e.target.closest("[data-tip]");
  if (!el) { tip.hidden = true; return; }
  tip.textContent = el.dataset.tip;
  tip.hidden = false;
  const x = Math.min(e.clientX + 14, window.innerWidth - tip.offsetWidth - 8);
  const y = Math.min(e.clientY + 14, window.innerHeight - tip.offsetHeight - 8);
  tip.style.left = `${x}px`;
  tip.style.top = `${y}px`;
});

/* ---------- colour for the diverging heatmap (win % around 50) ---------- */
function cssVar(name) {
  return getComputedStyle(document.querySelector(".viz-root")).getPropertyValue(name).trim();
}
function hexToLin(hex) {
  const n = parseInt(hex.replace("#", ""), 16);
  return [16, 8, 0].map((s) => { const c = ((n >> s) & 255) / 255; return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; });
}
function linToHex(lin) {
  return "#" + lin.map((c) => {
    const v = c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055;
    return Math.round(Math.max(0, Math.min(1, v)) * 255).toString(16).padStart(2, "0");
  }).join("");
}
function divergingColor(winPct) {
  const t = Math.max(-1, Math.min(1, (winPct - 50) / 40)); // saturates at 10% and 90%
  const mid = hexToLin(cssVar("--div-mid"));
  const pole = hexToLin(cssVar(t >= 0 ? "--div-pos" : "--div-neg"));
  const a = Math.abs(t);
  const lin = mid.map((m, i) => m + (pole[i] - m) * a);
  const lum = 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2];
  return { bg: linToHex(lin), fg: lum > 0.22 ? "#191919" : "#ffffff" };
}

function barCell(value, tipText) {
  const w = value == null ? 0 : Math.max(0, Math.min(100, value));
  return `<div class="bar-cell" data-tip="${esc(tipText)}"><div class="track"><div class="fill" style="width:${w}%"></div></div><span class="val">${fmtPct(value)}</span></div>`;
}

function meters(el, rows) {
  if (!rows.some((r) => r.n)) { el.innerHTML = `<div class="empty">No rounds captured for these filters yet.</div>`; return; }
  el.innerHTML = rows.map((r) => {
    const v = pct(r.won, r.n);
    return `<div class="row" data-tip="${esc(r.tip || `${r.label}: ${r.won} of ${r.n} rounds won`)}"><span>${esc(r.label)}</span>
      <div class="track"><div class="fill" style="width:${v ?? 0}%"></div></div>
      <span class="fig">${fmtPct(v)} <span class="muted">n=${r.n}</span></span></div>`;
  }).join("");
}
