// Small helpers shared by every page.
window.Site = (() => {
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const date = (d, o = {day: "numeric", month: "long", year: "numeric"}) => new Date(d + "T12:00:00Z").toLocaleDateString("en-GB", {...o, timeZone: "UTC"});
  const n = v => v == null || v === "" ? "–" : Number(v).toLocaleString("en-GB");
  // People counts are model output: two significant figures is already generous.
  const people = v => { if (v == null || v === "") return "–"; v = Number(v); if (v < 10) return v < 1 ? "0" : "under 10"; const k = 10 ** Math.max(1, Math.floor(Math.log10(v)) - 1); return (Math.round(v / k) * k).toLocaleString("en-GB"); };
  const times = t => (t || "").split(" ").filter(Boolean).map(x => x.slice(0, 2) + ":" + x.slice(2)).join(", ");
  const sats = s => (s || "").split(" ").filter(Boolean).map(x => ({N: "Suomi NPP", N20: "NOAA-20", N21: "NOAA-21"}[x] || x)).join(", ");
  const fig = (src, title, sub) => `<figure>${src ? `<button type="button" data-zoom="${esc(src)}" data-cap="${esc(title + " · " + sub)}"><img src="${esc(src)}" alt="${esc(title + ", " + sub)}" loading="lazy"></button>` : `<div class="none">No clear image</div>`}<figcaption>${esc(title)}<span>${esc(sub)}</span></figcaption></figure>`;
  const images = e => `<div class="imgs">${fig(e.before_true, "Before", e.before_date ? date(e.before_date) : "none in the 25 days before")}${fig(e.after_true, "After", e.after_date ? date(e.after_date) : "none in the 6 days after")}${fig(e.after_swir, "Heat view", "flames yellow, burnt ground dark red")}${fig(e.daily, "Wide view", "33 km across, " + date(e.date))}</div>`;

  // tooltips: any element with data-tip
  const tip = document.createElement("div"); tip.id = "tip"; document.body.append(tip);
  const show = e => { const t = e.target.closest && e.target.closest("[data-tip]"); if (!t) { tip.style.display = "none"; return; }
    tip.textContent = t.dataset.tip; tip.style.display = "block";
    tip.style.left = Math.min(innerWidth - tip.offsetWidth - 8, e.clientX + 14) + "px"; tip.style.top = Math.max(8, e.clientY - tip.offsetHeight - 12) + "px"; };
  addEventListener("pointermove", show); addEventListener("pointerdown", show);

  // click an image to enlarge it
  const dlg = document.createElement("dialog"); dlg.innerHTML = "<img alt=''><p></p>"; document.body.append(dlg);
  dlg.addEventListener("click", () => dlg.close());
  document.addEventListener("click", e => { const b = e.target.closest("[data-zoom]"); if (!b) return;
    dlg.querySelector("img").src = b.dataset.zoom; dlg.querySelector("img").alt = dlg.querySelector("p").textContent = b.dataset.cap; dlg.showModal(); });

  // redraw(width) now and whenever the element changes width
  const fit = (el, draw) => { let w = 0; new ResizeObserver(() => { const c = el.clientWidth; if (c && c !== w) { w = c; draw(c); } }).observe(el); };
  return {esc, date, n, people, times, sats, images, fit};
})();
