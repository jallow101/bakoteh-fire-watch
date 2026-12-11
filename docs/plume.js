// Gaussian smoke-plume model - same maths as pipeline/plume.py.
// Exposes window.Plume.
(function () {
  const DAY = { 2: "ABB", 3: "BBC", 5: "BCC", 6: "CDD", 99: "CDD" };
  const NIGHT = { 2: "EF", 3: "EF", 5: "DE", 6: "DD", 99: "DD" };
  const MIX = { A: 1500, B: 1200, C: 1000, D: 800, E: 300, F: 150 };
  const PEXP = { A: .15, B: .15, C: .20, D: .25, E: .30, F: .30 };
  const NAMES = { A: "very unstable", B: "unstable", C: "slightly unstable", D: "neutral", E: "stable", F: "very stable" };

  function stability(ws, sw, cc) {
    const row = [2, 3, 5, 6, 99].find(k => ws < k);
    if (sw > 25) return DAY[row][sw > 600 ? 0 : sw > 300 ? 1 : 2];
    return NIGHT[row][cc >= 50 ? 0 : 1];
  }
  function sigmas(x, c) {
    if (c === "A" || c === "B") return [0.32 * x / Math.sqrt(1 + 4e-4 * x), 0.24 * x * Math.sqrt(1 + 1e-3 * x)];
    if (c === "C") return [0.22 * x / Math.sqrt(1 + 4e-4 * x), 0.20 * x];
    if (c === "D") return [0.16 * x / Math.sqrt(1 + 4e-4 * x), 0.14 * x / Math.sqrt(1 + 3e-4 * x)];
    return [0.11 * x / Math.sqrt(1 + 4e-4 * x), 0.08 * x / Math.sqrt(1 + 1.5e-3 * x)];
  }
  const emission = (kgPerH, ef) => kgPerH * ef * 1e6 / 3600; // ug/s

  // Ground-level ug/m3 at offset (dx east, dy north) metres from the source.
  function conc(dx, dy, wdFrom, ws, cls, q, h, r0) {
    const to = ((wdFrom + 180) % 360) * Math.PI / 180, ux = Math.sin(to), uy = Math.cos(to);
    const x = dx * ux + dy * uy + r0;
    if (x <= 1) return 0;
    const y = -dx * uy + dy * ux;
    const u = Math.max(ws * Math.pow(h / 10, PEXP[cls]), 0.8);
    let [sy, sz] = sigmas(x, cls);
    sy = Math.hypot(sy, r0 / 2.15); sz = Math.hypot(sz, 2);
    const L = MIX[cls], cross = Math.exp(-(y * y) / (2 * sy * sy)), z = 1.5;
    if (sz > 0.8 * L) return q * cross / (Math.sqrt(2 * Math.PI) * u * sy * L);
    const vert = Math.exp(-((z - h) ** 2) / (2 * sz * sz)) + Math.exp(-((z + h) ** 2) / (2 * sz * sz));
    return q * cross * vert / (2 * Math.PI * u * sy * sz);
  }
  window.Plume = { stability, conc, emission, NAMES };
})();
