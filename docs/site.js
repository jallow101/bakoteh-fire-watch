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
  const images = e => `<div class="imgs">${fig(e.before_true, "Before", e.before_date ? date(e.before_date) : "none in the 25 days before")}${fig(e.after_true, "After", e.after_date ? date(e.after_date) : "none in the 6 days after")}${fig(e.after_swir, "Heat view", "flames yellow, burnt ground dark red")}${e.night ? fig(e.night, "Night heat", date(e.date) + (e.night_warmer_c >= 1 ? `, dump ${Math.round(e.night_warmer_c)} °C warmer than land nearby` : ", fire too small to stand out")) : ""}${fig(e.daily, "Wide view", "33 km across, " + date(e.date))}</div>`;

  // tooltips: any element with data-tip
  const tip = document.createElement("div"); tip.id = "tip"; document.body.append(tip);
  const show = e => { const t = e.target.closest && e.target.closest("[data-tip]"); if (!t) { tip.style.display = "none"; return; }
    tip.textContent = t.dataset.tip; tip.style.display = "block";
    tip.style.left = Math.min(innerWidth - tip.offsetWidth - 8, e.clientX + 14) + "px"; tip.style.top = Math.max(8, e.clientY - tip.offsetHeight - 12) + "px"; };
  addEventListener("pointermove", show); addEventListener("pointerdown", show);

  // on phones the menu scrolls sideways: bring the current page into view
  const here = document.querySelector(".site nav [aria-current]"); if (here) here.parentElement.scrollLeft = here.offsetLeft - 40;

  // click an image to enlarge it
  const dlg = document.createElement("dialog"); dlg.innerHTML = "<img alt=''><p></p>"; document.body.append(dlg);
  dlg.addEventListener("click", () => dlg.close());
  document.addEventListener("click", e => { const b = e.target.closest("[data-zoom]"); if (!b) return;
    dlg.querySelector("img").src = b.dataset.zoom; dlg.querySelector("img").alt = dlg.querySelector("p").textContent = b.dataset.cap; dlg.showModal(); });

  // redraw(width) now and whenever the element changes width
  const fit = (el, draw) => { let w = 0; new ResizeObserver(() => { const c = el.clientWidth; if (c && c !== w) { w = c; draw(c); } }).observe(el); };
  // what Meteosat saw on one day, as a sentence ("" if nothing)
  const hm = t => t.slice(11, 16);
  function meteosat(day) {
    const p = (((window.BAKOTEH || {}).meteosat || {}).events || []).flatMap(e => e.points).filter(x => x[0].startsWith(day)); if (!p.length) return "";
    const top = p.reduce((a, b) => b[1] > a[1] ? b : a), k = top[1] >= 100 ? 10 : 1;
    return `Meteosat saw fire ${p.length > 1 ? `between ${hm(p[0][0])} and ${hm(p[p.length - 1][0])}` : "at " + hm(p[0][0])} GMT, strongest at ${hm(top[0])} (about ${Math.round(top[1] / k) * k} MW in total). <a href="history.html#bigfires">See it every 10 minutes</a>`;
  }

  // ---- the dumpsite fence: [[lat, lon], ...]
  const xy = (la0, lo0) => ([la, lo]) => [(lo - lo0) * 111320 * Math.cos(la0 * Math.PI / 180), (la - la0) * 110640];
  function shape(f) {            // centre of area, hectares, metres around
    const [la, lo] = f[0], p = f.map(xy(la, lo)); let a = 0, x = 0, y = 0, len = 0;
    p.forEach(([x0, y0], i) => { const [x1, y1] = p[(i + 1) % p.length], k = x0 * y1 - x1 * y0; a += k / 2; x += k * (x0 + x1); y += k * (y0 + y1); len += Math.hypot(x1 - x0, y1 - y0); });
    return {lat: la + y / 6 / a / 110640, lon: lo + x / 6 / a / (111320 * Math.cos(la * Math.PI / 180)), area_ha: Math.round(Math.abs(a) / 1e3) / 10, length_m: len};
  }
  function fenceDist(f, pt) {    // metres outside the fence, 0 inside
    const p = f.map(xy(...pt)); let best = Infinity, inside = false;
    p.forEach(([ax, ay], i) => { const [bx, by] = p[(i + 1) % p.length], dx = bx - ax, dy = by - ay, t = Math.max(0, Math.min(1, -(ax * dx + ay * dy) / (dx * dx + dy * dy || 1e-9)));
      best = Math.min(best, Math.hypot(ax + t * dx, ay + t * dy)); if ((ay > 0) !== (by > 0) && 0 < dx * -ay / dy + ax) inside = !inside; });
    return inside ? 0 : best;
  }
  // settings being tried out in this browser (written by settings.html)
  const KEY = "bakoteh-settings";
  const draft = v => { try { if (v === undefined) return JSON.parse(localStorage.getItem(KEY)); v ? localStorage.setItem(KEY, JSON.stringify(v)) : localStorage.removeItem(KEY); return true; } catch (e) { return null; } };
  return {esc, date, n, people, times, sats, images, fig, fit, hm, meteosat, shape, fenceDist, draft};
})();
