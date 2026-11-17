/* ACE dust storm view (v1): wind-blown dust over the blueprint floor plan. Display only.
 *
 * One self-contained ES module (no imports). Mounted with
 *   st.components.v2.component("ace_dust", js=JS_TEXT, css=CSS_TEXT, isolate_styles=False)
 * only while the "Dust storm view" toggle is on and the Zones view shows. The default export is
 * called once per Streamlit rerun; it keeps ONE versioned singleton on window (window.__aceDust,
 * the same pattern as the people layer's window.__acePeople) and hands it the payload. The
 * returned cleanup runs only when Streamlit unmounts the component (toggle off, view switch).
 * See dust_layer/README.md for the payload.
 *
 * One <canvas> is appended to .st-key-bp_plan (the plan's padding box), pointer-events: none,
 * z-index 12: above the room buttons (8), door marks (9) and drop cues (10), below the people
 * figures (14) and a hovered room (30) with its tooltip.
 *
 * Hot loop rules: requestAnimationFrame only, no DOM reads, no allocations. Room rectangles,
 * colours and the haze gradient are cached and refreshed on a ResizeObserver callback or a new
 * payload. The loop stops by itself when nothing moves (Low dust, reduced motion, eased in).
 */

const VERSION = 1;
const NS = '__aceDust';
const STATS = '__aceDustStats';

const ZONE_IDS = [
  'office_1', 'office_2', 'office_3', 'office_4', 'office_5', 'office_6', 'loft',
  'meeting_room_1', 'meeting_room_2', 'meeting_room_3', 'meeting_room_4', 'meeting_room_5', 'meeting_room_6',
];
const MAX_PARTICLES = 600;       // hard cap
const AREA_PER_PARTICLE = 900;   // CSS px² of plan per particle at Severe
const WX = 0.5, WY = 0.866;      // wind direction (unit): blowing from the north-west toward the south-east
const N_CLOUDS = 5;
const MIN_BUDGET = 60;           // auto-reduce never goes below this
const SLOW_MS = 20;              // frame time that counts as slow ...
const SLOW_FOR_MS = 1000;        // ... when it lasts this long: budget x 0.7
const EASE_TAU = 1.0;            // s; the level reaches 95 % of a change in about 3 s
const MAX_DPR = 2;
// Alphas per theme. HAZE: the floor-wide haze at Severe (north edge; the south edge gets 45 % of
// it). ROOM: a room's extra haze at normalised PM2.5 1 and Severe dust. CAP: the combined haze over
// any room (and so over its text) never exceeds this. STREAK: [far, near] streak alpha at Severe.
const ALPHA = {
  dark: { haze: 0.07, room: 0.13, cap: 0.20, cloud: 0.11, streak: [0.50, 0.85] },
  light: { haze: 0.06, room: 0.12, cap: 0.19, cloud: 0.09, streak: [0.60, 0.90] },
};

const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const num = (v, d) => (typeof v === 'number' && isFinite(v) ? v : d);

function stats() {
  let s = window[STATS];
  if (!s || typeof s !== 'object') {
    // Page-lifetime counters for tests and troubleshooting (survive destroy on purpose).
    s = window[STATS] = { created: 0, destroyed: 0, instances: 0, loops: 0, frames: 0, syncs: 0, noops: 0 };
  }
  return s;
}

/* "#F59E0B" or "rgb(245, 158, 11)" -> "245,158,11" (null if unreadable) */
function rgbOf(text) {
  const t = String(text || '').trim();
  let m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(t);
  if (m) {
    let h = m[1];
    if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
    return parseInt(h.slice(0, 2), 16) + ',' + parseInt(h.slice(2, 4), 16) + ',' + parseInt(h.slice(4, 6), 16);
  }
  m = /^rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)/i.exec(t);
  return m ? Math.round(+m[1]) + ',' + Math.round(+m[2]) + ',' + Math.round(+m[3]) : null;
}

function singleton() {
  const st = stats();
  st.created += 1;
  st.instances += 1;

  let destroyed = false;
  let owner = null, plan = null, sig = '';
  let theme = 'dark', A = ALPHA.dark;
  let target = 0, level = 0;              // dust level 0..1: the payload's and the eased one
  const roomT = new Float32Array(ZONE_IDS.length);   // rooms' normalised PM2.5: target / eased
  const roomE = new Float32Array(ZONE_IDS.length);
  const rx = new Float32Array(ZONE_IDS.length), ry = new Float32Array(ZONE_IDS.length);
  const rw = new Float32Array(ZONE_IDS.length), rh = new Float32Array(ZONE_IDS.length);
  let nRooms = 0;
  let W = 0, H = 0, dpr = 1, area = 0;
  let amber = 'rgb(245,158,11)', orange = 'rgb(249,115,22)', grad = null;
  let rgbAmber = '245,158,11';
  // particles: x, y, speed (px/s), length (px), phase, layer (0 far, 1 near)
  const P = new Float32Array(MAX_PARTICLES * 6);
  let seeded = false, budget = MAX_PARTICLES, active = 0, reductions = 0;
  let raf = 0, lastT = 0, slowFor = 0, ema = 16.7, clock = 0, fresh = true, frames = 0;
  let hazeA = 0, maxRoomA = 0;
  const sprite = document.createElement('canvas'); sprite.width = sprite.height = 128;
  let spriteRgb = '';
  const CL = [];   // clouds: phase 0..1 along the wind path, speed, size (x plan min side), y offset 0..1, lobes
  for (let i = 0; i < N_CLOUDS; i++) CL.push({ ph: i / N_CLOUDS + Math.random() * 0.1, sp: 0.045 + Math.random() * 0.03, sz: 0.32 + Math.random() * 0.28, off: Math.random(), sq: 1.4 + Math.random() * 0.8 });
  const listeners = [];
  let ro = null;
  const mq = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  const reduced = () => !!(mq && mq.matches);

  const canvas = document.createElement('canvas');
  canvas.className = 'ace-dust-canvas';
  canvas.setAttribute('aria-hidden', 'true');
  const ctx = canvas.getContext('2d');

  function listen(target, type, fn, opts) {
    target.addEventListener(type, fn, opts);
    listeners.push([target, type, fn, opts]);
  }

  /* ------------------------------------------------------------ DOM reads (never per frame) */
  function attach() {
    const p = document.querySelector('.st-key-bp_plan');
    if (p && p === plan && canvas.parentNode === plan) return true;
    if (ro) ro.disconnect();
    plan = p;
    if (!plan) { if (canvas.parentNode) canvas.parentNode.removeChild(canvas); return false; }
    plan.appendChild(canvas);
    if (ro) ro.observe(plan);
    refresh();
    return true;
  }

  function readColours() {
    const cs = getComputedStyle(document.documentElement);
    const a = rgbOf(cs.getPropertyValue('--ace-amber'));
    const o = rgbOf(cs.getPropertyValue('--ace-orange'));
    if (a) { rgbAmber = a; amber = 'rgb(' + a + ')'; }
    if (o) orange = 'rgb(' + o + ')';
    if (spriteRgb !== rgbAmber) {   // soft round dust cloud, drawn once per colour
      spriteRgb = rgbAmber;
      const sx = sprite.getContext('2d');
      sx.clearRect(0, 0, 128, 128);
      const g = sx.createRadialGradient(64, 64, 0, 64, 64, 64);
      g.addColorStop(0, 'rgba(' + rgbAmber + ',1)');
      g.addColorStop(0.5, 'rgba(' + rgbAmber + ',0.45)');
      g.addColorStop(1, 'rgba(' + rgbAmber + ',0)');
      sx.fillStyle = g; sx.fillRect(0, 0, 128, 128);
    }
  }

  // Canvas size, room rectangles (relative to the plan's padding box), colours and the haze gradient.
  function refresh() {
    if (!plan || !plan.isConnected || !ctx) return;
    const w = plan.clientWidth, h = plan.clientHeight;
    const d = Math.min(MAX_DPR, Math.max(1, window.devicePixelRatio || 1));
    if (w !== W || h !== H || d !== dpr) {
      W = w; H = h; dpr = d; area = w * h;
      canvas.width = Math.max(1, Math.round(w * d));
      canvas.height = Math.max(1, Math.round(h * d));
      if (!seeded) seed();
    }
    // particle budget from the plan's area (capped); once auto-reduced it never grows back
    const byArea = clamp(Math.round(area / AREA_PER_PARTICLE), MIN_BUDGET, MAX_PARTICLES);
    budget = reductions ? Math.min(budget, byArea) : byArea;
    const pr = plan.getBoundingClientRect();
    const ox = pr.left + plan.clientLeft, oy = pr.top + plan.clientTop;
    nRooms = 0;
    for (let i = 0; i < ZONE_IDS.length; i++) {
      const el = plan.querySelector('.st-key-clk_room_' + ZONE_IDS[i]);
      const r = el && el.querySelector('.ace-room') ? el.getBoundingClientRect() : null;
      if (!r || r.width < 2) { rw[i] = 0; continue; }
      rx[i] = r.left - ox; ry[i] = r.top - oy; rw[i] = r.width; rh[i] = r.height;
      nRooms += 1;
    }
    readColours();
    grad = ctx.createLinearGradient(0, 0, 0, Math.max(1, H));
    grad.addColorStop(0, 'rgba(' + rgbAmber + ',1)');
    grad.addColorStop(1, 'rgba(' + rgbAmber + ',0.45)');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.lineCap = 'round';
  }

  function seed() {
    seeded = W > 0 && H > 0;
    for (let i = 0; i < MAX_PARTICLES; i++) spawn(i, true);
  }

  // New particle on the wind's upwind edges (north, then west), or anywhere when seeding (seedAny).
  function spawn(i, seedAny) {
    const k = i * 6, near = Math.random() < 0.45 ? 1 : 0;
    const len = near ? 12 + Math.random() * 22 : 6 + Math.random() * 10;
    if (seedAny) { P[k] = Math.random() * W; P[k + 1] = Math.random() * H; }
    else {
      const t = Math.random() * (W + H * (WX / WY));
      if (t < W) { P[k] = t; P[k + 1] = -len; } else { P[k] = -len; P[k + 1] = (t - W) * (WY / WX) * Math.random(); }
    }
    P[k + 2] = near ? 230 + Math.random() * 130 : 120 + Math.random() * 80;
    P[k + 3] = len;
    P[k + 4] = Math.random() * 6.283;
    P[k + 5] = near;
  }

  /* ------------------------------------------------------------ the loop */
  function kick() {
    if (destroyed || raf || document.hidden) return;
    fresh = true;
    raf = requestAnimationFrame(frame);
    st.loops += 1;
  }
  function stop() {
    if (raf) { cancelAnimationFrame(raf); raf = 0; st.loops -= 1; }
  }

  function frame(now) {
    raf = 0; st.loops -= 1;
    if (destroyed || document.hidden) return;
    const rawDt = fresh ? 16.7 : now - lastT;
    lastT = now; fresh = false;
    const dt = Math.min(0.05, rawDt / 1000);
    frames += 1; st.frames += 1;
    // auto-reduce: a frame time above SLOW_MS (smoothed) for SLOW_FOR_MS in a row cuts the budget
    ema += (rawDt - ema) * 0.1;
    if (ema > SLOW_MS && active > 0) {
      slowFor += rawDt;
      if (slowFor >= SLOW_FOR_MS && budget > MIN_BUDGET) {
        budget = Math.max(MIN_BUDGET, Math.floor(budget * 0.7));
        reductions += 1; slowFor = 0;
      }
    } else slowFor = 0;
    const moving = advance(dt);
    draw();
    if (moving) { raf = requestAnimationFrame(frame); st.loops += 1; }
  }

  // Eases the level and the rooms; moves the particles. Returns whether another frame is needed.
  function advance(dt) {
    const still = reduced();
    const k = still ? 1 : 1 - Math.exp(-dt / EASE_TAU);
    let easing = false;
    level += (target - level) * k;
    if (Math.abs(target - level) < 0.002) level = target; else easing = true;
    for (let i = 0; i < ZONE_IDS.length; i++) {
      roomE[i] += (roomT[i] - roomE[i]) * k;
      if (Math.abs(roomT[i] - roomE[i]) < 0.002) roomE[i] = roomT[i]; else easing = true;
    }
    active = still || level < 0.04 ? 0 : Math.round(budget * (0.18 + 0.82 * level));
    if (!active) return easing;
    clock += dt;
    const gust = (0.7 + 0.5 * level) * (1 + 0.18 * Math.sin(clock * 0.9));   // gusting wind
    for (let i = 0; i < active; i++) {
      const j = i * 6;
      const v = P[j + 2] * gust;
      const w = Math.sin(P[j + 4] + clock * 1.7) * 18;           // turbulence across the wind
      P[j] += (WX * v - WY * w) * dt;
      P[j + 1] += (WY * v + WX * w) * dt;
      if (P[j + 1] - P[j + 3] > H || P[j] - P[j + 3] > W) spawn(i, false);
    }
    return true;
  }

  function draw() {
    if (!ctx || !W || !H) return;
    ctx.clearRect(0, 0, W, H);
    // floor-wide haze, densest at the north edge where the wind comes in
    hazeA = A.haze * level;
    if (hazeA > 0.002 && grad) {
      ctx.globalAlpha = hazeA;
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, W, H);
    }
    // each room's own haze follows its PM2.5; faint even at Low, never above the cap over text
    const roomMax = Math.max(0, 1 - (1 - A.cap) / (1 - hazeA));
    const scale = A.room * (0.2 + 0.8 * level);
    maxRoomA = 0;
    ctx.fillStyle = amber;
    for (let i = 0; i < ZONE_IDS.length; i++) {
      if (!rw[i]) continue;
      const a = Math.min(roomMax, scale * roomE[i]);
      if (a < 0.003) continue;
      if (a > maxRoomA) maxRoomA = a;
      ctx.globalAlpha = a;
      ctx.fillRect(rx[i], ry[i], rw[i], rh[i]);
    }
    // clouds: big soft dust banks sweeping along the wind (from Medium up)
    const cl = A.cloud * Math.max(0, (level - 0.15) / 0.85);
    if (cl > 0.004 && spriteRgb) {
      const m = Math.min(W, H), reach = W * WX + H * WY;
      for (let i = 0; i < N_CLOUDS; i++) {
        const c = CL[i], size = m * c.sz;
        const along = ((c.ph + clock * c.sp) % 1) * (reach + size * 2) - size;   // 0..reach along the wind
        const across = (c.off - 0.5) * (W * WY + H * WX);
        const cx = W * 0.5 + (along - reach * 0.5) * WX - across * WY, cy = H * 0.5 + (along - reach * 0.5) * WY + across * WX;
        ctx.globalAlpha = cl;
        ctx.drawImage(sprite, cx - size * c.sq * 0.5, cy - size * 0.5, size * c.sq, size);
      }
    }
    // streaks: far layer then near layer, one path each
    if (active) {
      const fade = 0.55 + 0.45 * level;
      for (let layer = 0; layer < 2; layer++) {
        ctx.globalAlpha = A.streak[layer] * fade;
        ctx.strokeStyle = layer ? amber : orange;
        ctx.lineWidth = layer ? 1.7 : 1.1;
        ctx.beginPath();
        for (let i = 0; i < active; i++) {
          const j = i * 6;
          if (P[j + 5] !== layer) continue;
          const x = P[j], y = P[j + 1], len = P[j + 3];
          ctx.moveTo(x, y);
          ctx.lineTo(x - WX * len, y - WY * len);
        }
        ctx.stroke();
      }
    }
    ctx.globalAlpha = 1;
  }

  /* ------------------------------------------------------------ payload */
  function sync(d, comp) {
    if (destroyed) return;
    st.syncs += 1;
    if (comp && comp.parentElement) owner = comp.parentElement;
    const attached = attach();
    const s = JSON.stringify(d);
    if (s === sig && attached) { st.noops += 1; if (!raf && needsFrames()) kick(); return; }   // equal payload: nothing to do
    const themeChanged = d.theme !== theme;
    sig = s;
    theme = d.theme === 'light' ? 'light' : 'dark';
    A = ALPHA[theme];
    target = clamp(num(d.level, 0), 0, 1);
    const rooms = d.rooms && typeof d.rooms === 'object' ? d.rooms : {};
    for (let i = 0; i < ZONE_IDS.length; i++) roomT[i] = clamp(num(rooms[ZONE_IDS[i]], 0), 0, 1);
    if (reduced()) { level = target; roomE.set(roomT); }      // reduced motion: static haze, no easing
    refresh();
    // A theme switch restyles the page in the same rerun; read the colours again once it has.
    if (themeChanged) requestAnimationFrame(() => { if (!destroyed) { readColours(); refresh(); draw(); } });
    draw();
    kick();
  }

  function needsFrames() {
    return !reduced() && (target >= 0.04 || Math.abs(target - level) >= 0.002);
  }

  function onResize() {
    if (destroyed) return;
    refresh();
    draw();               // in the same frame: the canvas never shows stretched or blank
  }

  function destroy() {
    if (destroyed) return;
    destroyed = true;
    stop();
    if (ro) { ro.disconnect(); ro = null; }
    for (let i = 0; i < listeners.length; i++) {
      const l = listeners[i];
      l[0].removeEventListener(l[1], l[2], l[3]);
    }
    listeners.length = 0;
    if (canvas.parentNode) canvas.parentNode.removeChild(canvas);
    plan = null;
    st.instances -= 1;
    st.destroyed += 1;
    if (window[NS] === api) { try { delete window[NS]; } catch (err) { window[NS] = undefined; } }
  }

  const api = {
    v: VERSION,
    sync,
    destroy,
    get owner() { return owner; },
    // Read-only snapshot for tests and troubleshooting.
    debug() {
      return {
        v: VERSION, attached: !!plan && canvas.parentNode === plan, running: !!raf, theme, target, level,
        active, budget, reductions, frames, dpr, W, H, cw: canvas.width, ch: canvas.height, rooms: nRooms,
        hazeA, maxRoomA, cap: A.cap, reduced: reduced(), stats: Object.assign({}, st),
        canvases: document.querySelectorAll('canvas.ace-dust-canvas').length,
      };
    },
  };

  if (typeof ResizeObserver === 'function') ro = new ResizeObserver(onResize);
  listen(document, 'visibilitychange', () => { if (document.hidden) stop(); else if (needsFrames()) kick(); });
  listen(window, 'resize', onResize);
  if (mq && mq.addEventListener) listen(mq, 'change', () => { if (!destroyed) { draw(); kick(); } });
  return api;
}

export default function aceDust(component) {
  const c = component || {};
  const d = c.data;
  let inst = window[NS];
  if (inst && inst.v !== VERSION) { inst.destroy(); inst = null; }
  if (!d || typeof d !== 'object' || d.v !== 1) return function () {};
  if (!inst) inst = window[NS] = singleton();
  inst.sync(d, c);
  const mine = c.parentElement || null;
  // Called by Streamlit only when the component unmounts (toggle off, view switch).
  return function cleanup() {
    const cur = window[NS];
    if (cur && (!mine || !cur.owner || cur.owner === mine)) cur.destroy();
  };
}
