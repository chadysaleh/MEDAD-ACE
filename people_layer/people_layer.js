/* ACE people layer (v1): cartoon people on the blueprint floor plan.
 *
 * One self-contained ES module (no imports). Mounted with
 *   st.components.v2.component("ace_people", js=JS_TEXT, css=CSS_TEXT, isolate_styles=False)
 * The default export is called once per Streamlit rerun; it keeps ONE versioned singleton on
 * window (window.__acePeople, same pattern as the plan resizer window.__aceBp) and reconciles:
 * one DOM node per person id for that person's whole life, animated from where it is now to
 * where the payload says it should be. See people_sim_contract.md for the payload and the event.
 *
 * Static code only: nothing from the payload is ever inserted as HTML.
 */

const VERSION = 1;
const NS = '__acePeople';
const MEM = '__acePeopleMem';

/* ------------------------------------------------------------------ plan topology
 * Zone ids are the contract vocabulary; the geometry is read live from the DOM.
 * Each room has one door on the side that faces a gutter or the hallway. */
const ZONE_IDS = [
  'office_1', 'office_2', 'office_3', 'office_4', 'office_5', 'office_6', 'loft',
  'meeting_room_1', 'meeting_room_2', 'meeting_room_3', 'meeting_room_4', 'meeting_room_5', 'meeting_room_6',
];
const DOORS = {
  office_1: { side: 'b', f: 0.72 }, office_2: { side: 'b', f: 0.28 },
  office_5: { side: 't', f: 0.72 }, office_6: { side: 't', f: 0.28 },
  office_3: { side: 'r' }, office_4: { side: 'l' },
  loft: { side: 'b' },
  meeting_room_1: { side: 'b', f: 0.5 }, meeting_room_2: { side: 'b', f: 0.5 }, meeting_room_3: { side: 'b', f: 0.5 },
  meeting_room_4: { side: 't', f: 0.5 }, meeting_room_5: { side: 't', f: 0.5 }, meeting_room_6: { side: 't', f: 0.5 },
};
// The loft is open plan: besides its door onto the meeting-room gutter it opens onto the office
// corridor above it (the engine's grid puts the loft right below the two offices).
const LOFT_TOP = 'loft~t';
const DEFAULT_CAP = (z) => (z.indexOf('office') === 0 ? 2 : 3);
const HALL_SPOTS = 8;
/* Walking pace, in figure heights per second. A walk on a reserved slot is timed to end when the
 * engine moves the person into the room (eta sim steps after the departure payload), so the figure and
 * the room headcount change together. Long routes speed up to a brisk walk with longer strides; spare
 * time is spent standing outside the destination door, never walking slower than V_MIN unless there is
 * no clear place to stand. */
const V_NORM = 3.4, V_MIN = 1.5, V_MAX = 11, V_MAX_PX = 190;

/* ------------------------------------------------------------------ figure art
 * Original, deliberately simple characters: round head, capsule body, two legs.
 * viewBox 26 x 40, feet on y = 37.2. Tones are illustration colours (fixed); the
 * outline and the contact shadow come from the palette variables in the CSS. */
const AR = 26 / 40;            // drawing width / height
const FOOT = 2.8 / 40;         // part of the drawing below the feet line (contact shadow)
const SKIN = ['#F8D9BF', '#EFC29B', '#D9A574', '#AD7646', '#7E4E2C'];
const HAIR = ['#2C2019', '#1A1C22', '#6B4526', '#BC8032', '#8E3D24', '#AEB4C0'];
const SHIRT = ['#22B8CF', '#F2A33A', '#EF6B8B', '#34C38F', '#9D8CFA', '#4F8FF7', '#F4845F', '#E6EBF2'];
const LEGS = ['#3E4B68', '#5B6579', '#6F5B49', '#313D5A'];
const HAIR_STYLES = [
  // 0 crop
  '<path class="hr" d="M5.5 9.3A7.5 7.5 0 0 1 20.5 9.3Q17 6.3 13 6.5Q9 6.3 5.5 9.3Z"/>',
  // 1 side swoop
  '<path class="hr" d="M5.5 9.8A7.5 7.5 0 0 1 20.5 9.8Q20.2 7.2 17.6 6.2Q13 9.6 5.5 9.8Z"/>',
  // 2 bob
  '<path class="hr" d="M4.9 16.4Q4.5 9.2 5.5 8.7A7.6 7.6 0 0 1 20.5 8.7Q21.5 9.2 21.1 16.4Q19.3 15.2 18.9 9.3Q13 6.9 7.1 9.3Q6.7 15.2 4.9 16.4Z"/>',
  // 3 top bun
  '<circle class="hr" cx="13" cy="1.9" r="2.7"/><path class="hr" d="M5.5 9.3A7.5 7.5 0 0 1 20.5 9.3Q17 6.5 13 6.7Q9 6.5 5.5 9.3Z"/>',
  // 4 curls
  '<path class="hr" d="M5.3 10.2Q3.6 8.6 5 6.6Q4.6 4 7.2 3.4Q8.4 1 11 1.8Q13 0.4 15 1.8Q17.6 1 18.8 3.4Q21.4 4 21 6.6Q22.4 8.6 20.7 10.2Q18.6 6.6 13 6.8Q7.4 6.6 5.3 10.2Z"/>',
];

function figureSVG(look) {
  const n = Math.abs(Math.floor(Number(look) || 0));
  const skin = SKIN[n % 5];
  const hair = HAIR[Math.floor(n / 5) % 6];
  const style = HAIR_STYLES[Math.floor(n / 30) % 5];
  const shirt = SHIRT[Math.floor(n / 150) % 8];
  const legs = LEGS[Math.floor(n / 1200) % 4];
  const delay = -((n % 3700) / 1000).toFixed(2);
  return (
    '<svg class="ace-ppl-svg" viewBox="0 0 26 40" focusable="false" aria-hidden="true" style="--d:' + delay + 's;' +
    '--sk:' + skin + ';--hc:' + hair + ';--st:' + shirt + ';--lg:' + legs + '">' +
    '<ellipse class="sh" cx="13" cy="37.3" rx="7.4" ry="2"/>' +
    '<g class="bob">' +
    '<g class="leg la"><rect class="lg" x="8.3" y="26.4" width="4.1" height="9.4" rx="1.6"/><rect class="sho" x="7.7" y="34.2" width="5.1" height="3" rx="1.45"/></g>' +
    '<g class="leg lb"><rect class="lg" x="13.6" y="26.4" width="4.1" height="9.4" rx="1.6"/><rect class="sho" x="13.2" y="34.2" width="5.1" height="3" rx="1.45"/></g>' +
    '<g class="arm aa"><rect class="st" x="4.2" y="16.6" width="3.6" height="9.4" rx="1.8"/><circle class="sk" cx="6" cy="26.2" r="1.65"/></g>' +
    '<g class="arm ab"><rect class="st" x="18.2" y="16.6" width="3.6" height="9.4" rx="1.8"/><circle class="sk" cx="20" cy="26.2" r="1.65"/></g>' +
    '<rect class="st" x="7.1" y="15.4" width="11.8" height="13.4" rx="4.4"/>' +
    '<g class="hd"><circle class="sk" cx="13" cy="9.6" r="7.3"/>' + style +
    '<g class="fc"><g class="ey"><circle cx="10.3" cy="10.9" r="1.05"/><circle cx="15.7" cy="10.9" r="1.05"/></g>' +
    '<path class="sm" d="M11.3 13.5Q13 14.9 14.7 13.5"/></g>' +
    '<circle class="hr bk" cx="13" cy="9.6" r="7.3"/></g>' +
    '</g></svg>'
  );
}

/* ------------------------------------------------------------------ small helpers */
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const mid = (a, b) => (a + b) / 2;
const dist = (p, q) => Math.hypot(p.x - q.x, p.y - q.y);
const easeOut = (t) => 1 - Math.pow(1 - clamp(t, 0, 1), 3);

function memory() {
  let m = window[MEM];
  if (!m || typeof m !== 'object' || !m.live) {
    // Page-lifetime record (survives destroy on purpose): the contract needs a `cid` made once per
    // page load and a `seq` that never restarts, and a remount must tell known people from new ones.
    m = window[MEM] = {
      cid: Math.random().toString(36).slice(2, 8) + Date.now().toString(36).slice(-4),
      seq: 0, seen: {},
      live: { instances: 0, listeners: 0, observers: 0, raf: 0, nodes: 0 },
    };
  }
  return m;
}

/* Free rectangles of a room: every maximal-ish empty box between the text blocks. */
function freeRects(inner, obs, gap, minW, minH) {
  const xs = [inner.x1, inner.x2], ys = [inner.y1, inner.y2];
  for (const o of obs) {
    xs.push(clamp(o.x1 - gap, inner.x1, inner.x2), clamp(o.x2 + gap, inner.x1, inner.x2));
    ys.push(clamp(o.y1 - gap, inner.y1, inner.y2), clamp(o.y2 + gap, inner.y1, inner.y2));
  }
  const uniq = (a) => a.sort((p, q) => p - q).filter((v, i, s) => i === 0 || v - s[i - 1] > 0.5);
  const X = uniq(xs), Y = uniq(ys), out = [];
  for (let i = 0; i < X.length; i++) for (let j = i + 1; j < X.length; j++) {
    const x1 = X[i], x2 = X[j];
    if (x2 - x1 < minW) continue;
    for (let k = 0; k < Y.length; k++) for (let l = k + 1; l < Y.length; l++) {
      const y1 = Y[k], y2 = Y[l];
      if (y2 - y1 < minH) continue;
      let hit = false;
      for (const o of obs) {
        if (o.x1 - gap < x2 - 0.25 && o.x2 + gap > x1 + 0.25 && o.y1 - gap < y2 - 0.25 && o.y2 + gap > y1 + 0.25) { hit = true; break; }
      }
      if (!hit) out.push({ x1, y1, x2, y2, w: x2 - x1, h: y2 - y1 });
    }
  }
  return out;
}

const GX = 3, GY = 3;               // minimum spacing between two figures
const hits = (a, b, g) => a.x1 - g < b.x2 && a.x2 + g > b.x1 && a.y1 - g < b.y2 && a.y2 + g > b.y1;
/* Largest figure height that lets n figures stand in rect with c columns. */
function fitH(rect, n, c) {
  const r = Math.ceil(n / c);
  return Math.min((rect.w - (c - 1) * GX) / (c * AR), (rect.h - (r - 1) * GY) / r);
}
function arrangeBonus(rect, n, c, tallRoom) {
  const r = Math.ceil(n / c);
  if (c === 1 && n > 1) return tallRoom && rect.h > 2 * rect.w ? 1.25 : 0.9;   // a column only suits a tall, narrow space
  if (r === 1) return 1.15;                                        // a tidy row on the floor line
  return 1;
}

function singleton() {
  const mem = memory();
  const live = mem.live;
  live.instances += 1;

  let destroyed = false;
  let plan = null, root = null;
  let data = null, sig = '', capsSig = '', trigger = null, owner = null, stepMs = 2000, caps = {};
  let firstSync = true, waitingForPlan = false;
  const figs = new Map();
  let L = null, dirty = true, needApply = false, raf = 0, lastT = 0, idle = true;
  let drag = null, hotEl = null, hotFig = null, swallowClickUntil = 0;
  let sizeKey = '', sizeMin = 0;
  let lastSpawn = 0, lastLeave = 0, flashUntil = 0, flashEl = null;
  const hallUse = {};
  const cues = {}, doorEls = {};
  let entrEl = null;
  const listeners = [];
  const observed = new Set();
  const roomEls = {};
  let ro = null, mo = null;
  const mq = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  const reduced = () => !!(mq && mq.matches);
  const range = document.createRange();

  function listen(target, type, fn, opts) {
    target.addEventListener(type, fn, opts);
    listeners.push([target, type, fn, opts]);
    live.listeners += 1;
  }
  function kick() {
    if (destroyed || raf) return;
    raf = requestAnimationFrame(frame);
    live.raf = 1;
  }
  function markDirty() { dirty = true; kick(); }
  // ResizeObserver runs after layout and before paint: re-place everybody in the same frame, so
  // figures never trail their rooms while the plan is being resized.
  function flushLayout() {
    if (destroyed) return;
    dirty = true;
    if (!plan || !plan.isConnected || !root || root.parentNode !== plan) { kick(); return; }
    measure();
    needApply = false;
    applyLayout();
    if (L) { const now = performance.now(); figs.forEach((f) => render(f, now)); }
    if (drag && drag.active) paintCues();
  }

  /* -------------------------------------------------------------- DOM scaffolding */
  function buildRoot() {
    root = document.createElement('div');
    root.className = 'ace-ppl-root';
    root.setAttribute('aria-hidden', 'true');
    root.setAttribute('data-ready', '0');
    live.nodes += 1;
    for (const z of ZONE_IDS) {
      const d = document.createElement('i');
      d.className = 'ace-ppl-door';
      d.setAttribute('data-room', z);
      d.setAttribute('data-side', DOORS[z].side);
      root.appendChild(d);
      doorEls[z] = d;
      const c = document.createElement('i');
      c.className = 'ace-ppl-cue';
      c.setAttribute('data-cue', z);
      root.appendChild(c);
      cues[z] = c;
    }
    const d2 = document.createElement('i');
    d2.className = 'ace-ppl-door';
    d2.setAttribute('data-room', 'loft');
    d2.setAttribute('data-side', 't');
    root.appendChild(d2);
    doorEls[LOFT_TOP] = d2;
    entrEl = document.createElement('i');
    entrEl.className = 'ace-ppl-entr';
    const lab = document.createElement('span');
    lab.textContent = 'ENTRANCE';
    entrEl.appendChild(lab);
    root.appendChild(entrEl);

    listen(root, 'pointerdown', onDown);
    listen(root, 'pointermove', onMove);
    listen(root, 'pointerup', onUp);
    listen(root, 'pointercancel', onCancel);
    listen(root, 'lostpointercapture', onCancel);
    listen(root, 'pointerover', onOver);
    listen(root, 'pointerout', onOut);
    listen(root, 'contextmenu', (e) => { if (figOf(e.target)) e.preventDefault(); });
    listen(root, 'dragstart', (e) => e.preventDefault());
    // A click that starts on a figure never reaches the app (the room button is a sibling, not an
    // ancestor, but React's root listener would still see it).
    listen(root, 'click', (e) => { e.stopPropagation(); });
  }

  function attach() {
    const p = document.querySelector('.st-key-bp_plan');
    if (p && p === plan && root.parentNode === plan) return true;
    if (plan !== p) {
      if (ro) { ro.disconnect(); observed.clear(); }
      for (const z of ZONE_IDS) roomEls[z] = null;
      if (drag) endDrag('cancel');
      setHot(null, null);
    }
    plan = p;
    if (!plan) { if (root.parentNode) root.parentNode.removeChild(root); L = null; return false; }
    plan.appendChild(root);
    watch(plan);
    dirty = true;
    return true;
  }
  function watch(el) {
    if (!ro || observed.has(el)) return;
    observed.add(el);
    ro.observe(el);
  }
  function roomEl(z) {
    let el = roomEls[z];
    if (el && el.isConnected && plan.contains(el)) return el;
    el = plan.querySelector('.st-key-clk_room_' + z);
    roomEls[z] = el || null;
    if (el) watch(el);
    return el;
  }

  /* -------------------------------------------------------------- layout: DOM reads only */
  function measure() {
    dirty = false;
    needApply = true;
    L = null;
    if (!plan || !plan.isConnected || !root.isConnected) return;
    const rr = root.getBoundingClientRect();
    if (rr.width < 60 || rr.height < 60) return;
    const em = parseFloat(getComputedStyle(plan).fontSize) || 16;
    const rooms = {};
    for (const z of ZONE_IDS) {
      const el = roomEl(z);
      if (!el) return;
      const b = el.getBoundingClientRect();
      if (b.width < 8 || b.height < 8) return;
      const room = { x1: b.left - rr.left, y1: b.top - rr.top, x2: b.right - rr.left, y2: b.bottom - rr.top, obs: [] };
      room.w = room.x2 - room.x1; room.h = room.y2 - room.y1;
      // Text blocks are measured relative to the .ace-room box, so the hover lift (a transform on
      // .ace-room) never shifts the slots. No node inside .ace-room is kept after this function.
      const ar = el.querySelector('.ace-room');
      if (ar) {
        const ab = ar.getBoundingClientRect();
        const parts = ar.querySelectorAll('.ace-room-id,.ace-room-name,.ace-room-meta,.ace-room-led,.ace-tables,.ace-loft-stats');
        for (let i = 0; i < parts.length; i++) {
          const e = parts[i];
          const eb = e.getBoundingClientRect();
          if (eb.width < 1 || eb.height < 1) continue;
          let x1 = eb.left, x2 = eb.right, y1 = eb.top, y2 = eb.bottom;
          const cl = e.classList;
          if (cl.contains('ace-room-meta') && e.parentNode && e.parentNode.classList && e.parentNode.classList.contains('ace-loft-stats')) continue;
          if (cl.contains('ace-room-name') || cl.contains('ace-room-meta') || cl.contains('ace-room-id')) {
            range.selectNodeContents(e);
            const cb = range.getBoundingClientRect();
            if (cb.width < 1) continue;
            // The text itself (its glyph boxes), not its stretched box or the line-height leading. Clipped to the
            // element, so a reading wrapped onto the hidden second line of .ace-room-meta adds nothing.
            x1 = Math.max(x1, cb.left); x2 = Math.min(x2, cb.right);
            y1 = Math.max(y1, cb.top); y2 = Math.min(y2, cb.bottom);
            if (y2 - y1 < 1) continue;
            if (cl.contains('ace-room-meta')) {
              // Reserve the widest the readings can get (4-digit CO2, 2-digit headcount, "MODERATE"),
              // so the free area does not change when a number or the band label changes.
              const band = e.querySelector('.b');
              const n = band ? (band.textContent || '').length : 0;
              const bw = band ? band.getBoundingClientRect().width : 0;
              if (n > 0 && bw > 0) {
                const cw = bw / n;
                let extra = Math.max(0, 8 - n) * cw;
                for (let k = 0, q = 0; k < e.children.length; k++) {
                  const kid = e.children[k];
                  if (kid === band) continue;
                  const tx = kid.lastChild && kid.lastChild.nodeType === 3 ? kid.lastChild.nodeValue.length : 0;
                  extra += Math.max(0, (q === 0 ? 4 : 2) - tx) * cw;
                  q += 1;
                }
                x2 = Math.min(eb.right, x2 + extra);
              }
            }
          }
          room.obs.push({ x1: x1 - ab.left, y1: y1 - ab.top, x2: x2 - ab.left, y2: y2 - ab.top });
        }
      }
      rooms[z] = room;
    }
    // The hallway label ("← HALLWAY · CORRIDOR C-1 →"): pausing figures stand clear of it.
    const label = [];
    const hall = plan.querySelector('.ace-hall');
    if (hall) {
      const hb = hall.getBoundingClientRect();
      const spans = hall.querySelectorAll('span');
      for (let i = 0; i < spans.length; i++) {
        range.selectNodeContents(spans[i]);
        const cb = range.getBoundingClientRect();
        const x1 = Math.max(cb.left, hb.left), x2 = Math.min(cb.right, hb.right);   // the hall clips its label
        if (cb.width < 1 || cb.height < 1 || x2 - x1 < 1) continue;
        label.push({ x1: x1 - rr.left, y1: cb.top - rr.top, x2: x2 - rr.left, y2: cb.bottom - rr.top });
      }
    }
    L = compute(rooms, rr.width, rr.height, em, label);
  }

  /* -------------------------------------------------------------- layout: pure geometry */
  function compute(rooms, W, H, em, label) {
    const z = em / 16;
    const base = clamp(27 * z, 20, 36);
    const MINF = 8;                    // smallest drawing; the hit area never goes below 28 x 28 px
    const PAD = 4;
    // Clearance between a figure and a text block, most generous first. A tighter gap is used only
    // where it lets the figures stand larger (a meeting room ~130 px wide has ~19 px between its name
    // and its readings).
    const GAPS = [5, 3, 1.5];
    const GAP_PREF = { 5: 1, 3: 0.97, 1.5: 0.93 };
    // pass 1: what each room could hold
    let fh = base;
    for (const id of ZONE_IDS) {
      const r = rooms[id];
      const n = Math.max(1, caps[id] | 0 || DEFAULT_CAP(id));
      r.cap = n;
      const inner = { x1: PAD, y1: PAD, x2: r.w - PAD, y2: r.h - PAD };
      r.cands = [];
      let best = 0, bestH = 0;
      if (inner.x2 - inner.x1 > 6 && inner.y2 - inner.y1 > 6) {
        for (const g of GAPS) {
          const rects = freeRects(inner, r.obs, g, MINF * AR, MINF);
          for (const rect of rects) for (let c = 1; c <= n; c++) {
            const h = fitH(rect, n, c);
            if (h < MINF) continue;
            const bonus = arrangeBonus(rect, n, c, r.h > 2 * r.w);
            r.cands.push({ rect, c, h, bonus, g });
            const s = Math.min(h, base) * bonus * GAP_PREF[g];
            if (s > best + 1e-6) { best = s; bestH = Math.min(h, base); }
          }
        }
      }
      r.fit = bestH;
      if (bestH > 0) fh = Math.min(fh, bestH);
    }
    fh = Math.max(MINF, Math.floor(fh * 2) / 2);
    // The fit depends on how wide the live readings are ("LOW" vs "MODERATE", 999 vs 1000). While the
    // plan geometry is unchanged the size may only shrink, so figures never pulse with the numbers.
    const key = Math.round(W) + '|' + Math.round(H) + '|' + em + '|' + capsSig;
    if (key === sizeKey) fh = Math.min(fh, sizeMin); else sizeKey = key;
    sizeMin = fh;
    const fw = fh * AR;

    const P = {};
    // pass 2: one stable position per (zone, slot), all figures the same size
    for (const id of ZONE_IDS) {
      const r = rooms[id];
      const n = r.cap;
      let pick = null, score = -1;
      for (const cd of r.cands) {
        if (cd.h < fh - 0.01) continue;
        const rows = Math.ceil(n / cd.c);
        const roomy = Math.min(cd.rect.w, n * fw * 2.4) * Math.min(cd.rect.h, rows * fh * 1.6);
        // arrangement first, then the widest clearance from the text, then room to breathe
        const s = cd.bonus * 1e7 + cd.g * 1e5 + roomy + cd.rect.x2 * 0.02 + cd.rect.y2 * 0.01;
        if (s > score) { score = s; pick = cd; }
      }
      r.cramped = !pick;
      r.gap = pick ? pick.g : 0;
      let rect, c;
      if (pick) { rect = pick.rect; c = pick.c; }
      else {
        // Last resort (never seen in the width/zoom sweeps): the largest box clear of text, figures
        // allowed to overlap one another there but never the text.
        let bestA = -1;
        rect = null;
        for (const q of freeRects({ x1: PAD, y1: PAD, x2: r.w - PAD, y2: r.h - PAD }, r.obs, 0.5, 2, 2)) {
          const a = Math.min(q.w, n * fw) * Math.min(q.h, fh);
          if (a > bestA) { bestA = a; rect = q; }
        }
        if (!rect) {
          const w = Math.max(fw, r.w - 2 * PAD), h = Math.max(fh, r.h - 2 * PAD);
          rect = { x1: r.w - PAD - w, y1: r.h - PAD - h, x2: r.w - PAD, y2: r.h - PAD, w, h };
        }
        c = n;
      }
      const rows = Math.ceil(n / c);
      const column = c === 1 && n > 1;
      const gx = c > 1 ? clamp((rect.w - c * fw) / c, pick ? GX : -fw * 0.8, fw * 0.85) : 0;
      const gy = rows > 1 ? clamp((rect.h - rows * fh) / rows, pick ? GY : -fh * 0.6, fh * (column ? 0.5 : 0.3)) : 0;
      const gw = c * fw + (c - 1) * gx, gh = rows * fh + (rows - 1) * gy;
      // Rows are anchored to the room's right side with a nominal text width, not the measured one,
      // so a reading that gets one digit wider does not nudge the people standing next to it.
      const lead = clamp(0.36 * (rect.x2 - PAD - 100 * z - gw), 0, Math.max(0, rect.w - gw));
      const left = column ? rect.x1 + (rect.w - gw) * 0.5 : rect.x2 - lead - gw;
      const bottom = rect.y2 - (rect.h - gh) * (column ? 0.5 : 0);
      r.slots = [];
      for (let i = 0; i < n; i++) {
        let col, row;
        if (column) { col = 0; row = rows - 1 - i; }        // slot 0 on top in a column
        else { row = Math.floor(i / c); col = c - 1 - (i % c); }   // slot 0 bottom right
        const inRow = column ? 1 : Math.min(c, n - row * c);
        const shift = column ? 0 : (c - inRow) * (fw + gx) / 2;   // centre a short upper row
        const cx = left + col * (fw + gx) + fw / 2 + (row > 0 ? shift : 0);
        const feet = bottom - row * (fh + gy) - fh * FOOT;
        // Whole pixels for crisp art, rounded toward the inside of the free box so the clearance holds.
        const fx = r.x1 + cx, fy = r.y1 + feet;
        const pt = { x: Math.round(fx), y: Math.floor(fy) };
        r.slots.push(pt);
        P['S:' + id + ':' + i] = pt;
      }
    }

    // Text anywhere on the plan, in plan coordinates: the readings of every room and the hallway label.
    const text = [];
    for (const id of ZONE_IDS) {
      const r = rooms[id];
      for (const o of r.obs) text.push({ x1: r.x1 + o.x1, y1: r.y1 + o.y1, x2: r.x1 + o.x2, y2: r.y1 + o.y2 });
    }
    for (const o of label || []) text.push(o);
    const boxAt = (x, y) => ({ x1: x - fw / 2, x2: x + fw / 2, y1: y - fh * (1 - FOOT), y2: y + fh * FOOT });
    const clearAt = (x, y, g) => { const b = boxAt(x, y); for (const o of text) if (hits(b, o, g)) return false; return true; };

    // gutter lines
    const o1 = rooms.office_1, o2 = rooms.office_2, o3 = rooms.office_3, o4 = rooms.office_4, o5 = rooms.office_5, o6 = rooms.office_6;
    const lf = rooms.loft, m1 = rooms.meeting_room_1, m2 = rooms.meeting_room_2, m3 = rooms.meeting_room_3;
    const m4 = rooms.meeting_room_4, m5 = rooms.meeting_room_5, m6 = rooms.meeting_room_6;
    const xV1 = mid(o3.x2, lf.x1), xV2 = mid(lf.x2, o4.x1);
    const yH1 = mid(Math.max(o1.y2, o2.y2), lf.y1), yH2 = mid(Math.max(m4.y2, m5.y2, m6.y2), Math.min(o5.y1, o6.y1));
    const bandTop = Math.max(m1.y2, m2.y2, m3.y2), bandBot = Math.min(m4.y1, m5.y1, m6.y1);
    const yHall = clamp(mid(bandTop, bandBot) + fh * 0.2, bandTop + 2, bandBot - 2);
    const xM12 = mid(m1.x2, m2.x1), xM23 = mid(m2.x2, m3.x1), xM45 = mid(m4.x2, m5.x1), xM56 = mid(m5.x2, m6.x1);
    const xC2 = mid(o5.x2, o6.x1), yLG = mid(lf.y2, Math.min(m1.y1, m2.y1, m3.y1));

    // Hallway pause spots: on the walking line (or, failing that, on the lower edge of the hallway), only
    // where a standing figure covers neither the hallway label nor the readings of the rooms around it.
    let spotY = yHall, spotX = null;
    const lo = xV1 + fw / 2 + 2, hi = xV2 - fw / 2 - 2;
    // ... nor anybody standing in a room slot next to the hallway
    const seated = [];
    for (const id of ZONE_IDS) for (const s of rooms[id].slots) seated.push(boxAt(s.x, s.y));
    for (const y of [yHall, clamp(bandBot - fh * FOOT - 1, yHall, bandBot)]) {
      const b0 = boxAt(0, y);
      const blocked = [];
      for (const o of text.concat(seated)) if (o.y1 - 2 < b0.y2 && o.y2 + 2 > b0.y1) blocked.push([o.x1 - fw / 2 - 2, o.x2 + fw / 2 + 2]);
      blocked.sort((a, b) => a[0] - b[0]);
      const free = [];
      let at = lo;
      for (const [a, b] of blocked) { if (a > at) free.push([at, Math.min(a, hi)]); at = Math.max(at, b); if (at >= hi) break; }
      if (at < hi) free.push([at, hi]);
      const cand = [];
      for (const [a, b] of free) {
        if (b < a) continue;
        const k = Math.floor((b - a) / (fw + 4)) + 1;
        for (let i = 0; i < k; i++) cand.push(k === 1 ? (a + b) / 2 : a + (b - a) * i / (k - 1));
      }
      if (cand.length >= 2) {
        spotY = y;
        spotX = [];
        for (let i = 0; i < HALL_SPOTS; i++) spotX.push(cand[cand.length >= HALL_SPOTS ? Math.round(i * (cand.length - 1) / (HALL_SPOTS - 1)) : i % cand.length]);
        spotX.sort((a, b) => a - b);
        break;
      }
    }
    const hallClear = !!spotX;
    if (!spotX) { spotX = []; for (let i = 0; i < HALL_SPOTS; i++) spotX.push(xV1 + (xV2 - xV1) * (i + 0.5) / HALL_SPOTS); }
    const hall = { x1: xV1, x2: xV2, y1: bandTop, y2: bandBot, y: yHall, py: spotY, clear: hallClear, label: label || [] };

    const N = (k, x, y) => { P[k] = { x, y }; return k; };
    const adj = {};
    const link = (a, b) => {
      const d = dist(P[a], P[b]);
      (adj[a] || (adj[a] = [])).push([b, d]);
      (adj[b] || (adj[b] = [])).push([a, d]);
    };
    const chain = (keys, axis) => {
      keys.sort((a, b) => P[a][axis] - P[b][axis] || (a < b ? -1 : 1));
      for (let i = 1; i < keys.length; i++) link(keys[i - 1], keys[i]);
    };
    const H1 = [N('j:V1H1', xV1, yH1), N('j:V2H1', xV2, yH1)];
    const H2 = [N('j:V1H2', xV1, yH2), N('j:V2H2', xV2, yH2), N('j:M45H2', xM45, yH2), N('j:M56H2', xM56, yH2), N('j:C2H2', xC2, yH2)];
    const V1 = ['j:V1H1', 'j:V1H2', N('j:V1HL', xV1, yHall)];
    const V2 = ['j:V2H1', 'j:V2H2', N('j:V2HL', xV2, yHall)];
    const HL = ['j:V1HL', 'j:V2HL', N('j:M12HL', xM12, yHall), N('j:M23HL', xM23, yHall), N('j:M45HL', xM45, yHall), N('j:M56HL', xM56, yHall)];
    // A pause spot is a leaf off the walking line (linked to the line's nodes either side of it): nobody
    // walks through a person standing there, and walkers never follow spot positions, which move with the label.
    for (let i = 0; i < HALL_SPOTS; i++) N('p:' + i, spotX[i], spotY);
    N('j:M23LG', xM23, yLG);

    const doorLen = clamp(Math.round(fh * 0.6), 12, 22);
    const doors = {};
    for (const id of ZONE_IDS) {
      const r = rooms[id], d = DOORS[id];
      let dx, dy, gxp, gyp, line;
      if (id === 'loft') { dx = clamp(xM23, r.x1 + doorLen, r.x2 - doorLen); dy = r.y2; gxp = dx; gyp = yLG; }
      else if (d.side === 'b' && id.indexOf('office') === 0) { dx = r.x1 + r.w * d.f; dy = r.y2; gxp = dx; gyp = yH1; line = H1; }
      else if (d.side === 't' && id.indexOf('office') === 0) { dx = r.x1 + r.w * d.f; dy = r.y1; gxp = dx; gyp = yH2; line = H2; }
      else if (d.side === 'r') { dx = r.x2; dy = clamp(yHall - fh * 0.2, r.y1 + doorLen, r.y2 - doorLen); gxp = xV1; gyp = dy; line = V1; }
      else if (d.side === 'l') { dx = r.x1; dy = clamp(yHall - fh * 0.2, r.y1 + doorLen, r.y2 - doorLen); gxp = xV2; gyp = dy; line = V2; }
      else if (d.side === 'b') { dx = r.x1 + r.w * d.f; dy = r.y2; gxp = dx; gyp = yHall; line = HL; }
      else { dx = r.x1 + r.w * d.f; dy = r.y1; gxp = dx; gyp = yHall; line = HL; }
      r.door = doors[id] = { x: dx, y: dy, side: d.side, len: doorLen };
      N('D:' + id, dx, dy);
      N('g:' + id, gxp, gyp);
      if (line) line.push('g:' + id);
    }
    // the loft's second door, onto the office corridor
    {
      const dx = clamp(mid(lf.x1, lf.x2), lf.x1 + doorLen, lf.x2 - doorLen);
      doors[LOFT_TOP] = { x: dx, y: lf.y1, side: 't', len: doorLen };
      N('D:' + LOFT_TOP, dx, lf.y1);
      N('g:' + LOFT_TOP, dx, yH1);
      H1.push('g:' + LOFT_TOP);
      link('D:' + LOFT_TOP, 'g:' + LOFT_TOP);
    }
    chain(H1, 'x'); chain(H2, 'x'); chain(V1, 'y'); chain(V2, 'y'); chain(HL, 'x');
    for (let i = 0; i < HALL_SPOTS; i++) {
      const x = spotX[i];
      let k = 0;
      while (k < HL.length - 2 && P[HL[k + 1]].x <= x) k++;
      link('p:' + i, HL[k]); link('p:' + i, HL[k + 1]);
    }
    link('j:M23HL', 'j:M23LG'); link('j:M23LG', 'g:loft');
    link('j:M45HL', 'j:M45H2'); link('j:M56HL', 'j:M56H2');
    N('E', xC2, H + 1); N('X', xC2, H + 6 + fh * 0.5);
    link('j:C2H2', 'E'); link('E', 'X');
    for (const id of ZONE_IDS) {
      link('D:' + id, 'g:' + id);
      const n = rooms[id].cap;
      for (let i = 0; i < n; i++) {
        link('S:' + id + ':' + i, 'D:' + id);
        if (id === 'loft') link('S:' + id + ':' + i, 'D:' + LOFT_TOP);
        for (let j = i + 1; j < n; j++) link('S:' + id + ':' + i, 'S:' + id + ':' + j);
      }
    }
    // Corridor points where a walker with time to spare may stand and wait without covering any text.
    const clear = {};
    for (const k in P) {
      const c0 = k.charCodeAt(0);
      if ((c0 === 103 || c0 === 106) && k.charCodeAt(1) === 58) {   // g: j:
        const b = boxAt(P[k].x, P[k].y);
        clear[k] = clearAt(P[k].x, P[k].y, 1.5) && !seated.some((s) => hits(b, s, 1));
      }
    }
    return { W, H, em, fh, fw, rooms, P, adj, hall, doors, clear, entrance: P.E };
  }

  /* -------------------------------------------------------------- layout: DOM writes only */
  function setVar(el, k, v) { if (el.style.getPropertyValue(k) !== v) el.style.setProperty(k, v); }
  function applyLayout() {
    if (!root) return;
    const ready = L ? '1' : '0';
    if (root.getAttribute('data-ready') !== ready) root.setAttribute('data-ready', ready);
    if (!L) return;
    const hitW = Math.max(28, Math.ceil(L.fw)), hitH = Math.max(28, Math.ceil(L.fh));
    setVar(root, '--ppl-h', L.fh + 'px');
    setVar(root, '--ppl-w', L.fw.toFixed(2) + 'px');
    setVar(root, '--ppl-hit-w', hitW + 'px');
    setVar(root, '--ppl-hit-h', hitH + 'px');
    setVar(root, '--ppl-foot', (L.fh * FOOT).toFixed(2) + 'px');
    for (const k in L.doors) {
      const d = L.doors[k], el = doorEls[k];
      if (!el) continue;
      const horiz = d.side === 'b' || d.side === 't';
      const w = horiz ? d.len : 5, h = horiz ? 5 : d.len;
      const s = 'translate3d(' + Math.round(d.x - w / 2) + 'px,' + Math.round(d.y - h / 2) + 'px,0)';
      if (el.style.transform !== s) el.style.transform = s;
      setVar(el, 'width', w + 'px'); setVar(el, 'height', h + 'px');
    }
    for (const z of ZONE_IDS) {
      const r = L.rooms[z];
      const c = cues[z];
      const cs = 'translate3d(' + r.x1.toFixed(1) + 'px,' + r.y1.toFixed(1) + 'px,0)';
      if (c.style.transform !== cs) c.style.transform = cs;
      setVar(c, 'width', r.w.toFixed(1) + 'px'); setVar(c, 'height', r.h.toFixed(1) + 'px');
    }
    const es = 'translate3d(' + Math.round(L.entrance.x) + 'px,' + Math.round(L.H) + 'px,0)';
    if (entrEl.style.transform !== es) entrEl.style.transform = es;
  }

  /* -------------------------------------------------------------- anchors and routes
   * An anchor is a key of L.P ("S:zone:slot", "D:zone", graph nodes, "E", "X") or, only as the
   * first point of a route, {a, b, t}: a point on the line between two adjacent anchors. Routes
   * are lists of anchors, never pixels, so a layout change moves a walk with the plan. */
  function pos(a) {
    if (!L) return null;
    if (typeof a === 'string') return L.P[a] || null;
    const p = L.P[a.a], q = L.P[a.b];
    if (!p || !q) return p || q || null;
    return { x: p.x + (q.x - p.x) * a.t, y: p.y + (q.y - p.y) * a.t };
  }
  function segRoom(a, b) {
    const pick = (k) => (typeof k === 'string' && k.charCodeAt(0) === 83 && k.charCodeAt(1) === 58 ? k.split(':')[1] : '');
    if (typeof a === 'string') return pick(a) || pick(b);
    return pick(a.a) || pick(a.b) || pick(b);
  }
  function locOf(f) {
    const r = f.route;
    if (!r) return f.at;
    const a = r.pts[r.i], b = r.pts[r.i + 1];
    if (r.t <= 0.0005) return a;
    if (r.t >= 0.9995) return b;
    if (typeof a === 'string') return { a, b, t: r.t };
    // a is {a, b, t0} and b is one of its two ends
    return b === a.b ? { a: a.a, b: a.b, t: a.t + (1 - a.t) * r.t } : { a: a.a, b: a.b, t: a.t * (1 - r.t) };
  }
  function planRoute(start, dest) {
    if (!L || !L.P[dest]) return null;
    if (start === dest) return null;
    const D = {}, prev = {}, done = {};
    const open = [];
    if (typeof start === 'string') { if (!L.P[start]) return null; D[start] = 0; open.push(start); }
    else {
      const p = L.P[start.a], q = L.P[start.b];
      if (!p || !q) return null;
      const d = dist(p, q);
      D[start.a] = d * start.t; D[start.b] = d * (1 - start.t);
      open.push(start.a, start.b);
    }
    while (open.length) {
      let bi = 0;
      for (let i = 1; i < open.length; i++) if (D[open[i]] < D[open[bi]]) bi = i;
      const u = open.splice(bi, 1)[0];
      if (done[u]) continue;
      done[u] = true;
      if (u === dest) break;
      // slots and hallway pause spots are leaves: never walk through somebody standing there
      if ((u.charCodeAt(0) === 83 || u.charCodeAt(0) === 112) && u !== start && !(typeof start === 'object' && (u === start.a || u === start.b))) continue;
      const nb = L.adj[u] || [];
      for (let i = 0; i < nb.length; i++) {
        const v = nb[i][0], nd = D[u] + nb[i][1];
        if (D[v] === undefined || nd < D[v] - 1e-9) { D[v] = nd; prev[v] = u; open.push(v); }
      }
    }
    if (D[dest] === undefined) return null;
    const pts = [];
    for (let k = dest; k !== undefined; k = prev[k]) pts.unshift(k);
    if (typeof start === 'object') pts.unshift(start);
    if (pts.length < 2) return null;
    const rooms = [];
    for (let i = 0; i < pts.length - 1; i++) rooms.push(segRoom(pts[i], pts[i + 1]));
    return { pts, rooms, i: 0, t: 0, len: D[dest] };
  }
  function segLen(r, i) {
    const p = pos(r.pts[i]), q = pos(r.pts[i + 1]);
    return p && q ? dist(p, q) : 0;
  }
  function advance(f, d, now) {
    const r = f.route;
    while (r && d >= 0) {
      const len = segLen(r, r.i);
      const left = len * (1 - r.t);
      if (d < left && len > 0.01) { r.t += d / len; return; }
      d -= left;
      if (r.i >= r.pts.length - 2) { arrive(f, now); return; }
      r.i += 1; r.t = 0;
      if (f.hold === r.i) return;          // early: stop at the waiting point outside the door
    }
  }
  function arrive(f, now) {
    const r = f.route;
    f.at = r.pts[r.pts.length - 1];
    f.route = null;
    f.dir = 'f';
    f.due = 0; f.hold = -1; f.waiting = false;
    f.arrivedAt = now;
    if (f.removed) { setOut(f, true); f.killAt = now + 240; }
  }
  // Untimed walks (to a hallway spot, back after a refused drop, out of the building).
  function speedFor(kind) {
    const k = clamp((L ? L.fh : 30) / 30, 0.75, 1.35);
    return kind === 'exit' ? 122 * k : 100 * k;
  }
  function remaining(r) {
    let s = segLen(r, r.i) * (1 - r.t);
    for (let i = r.i + 1; i < r.pts.length - 1; i++) s += segLen(r, i);
    return s;
  }
  // The last corridor point before the destination door where a person can stand without covering text,
  // a seated person or anybody already standing there (a pauser, another early walker).
  function standingNear(p, self) {
    let hit = false;
    figs.forEach((g) => {
      if (hit || g === self || g.removed || g.out) return;
      // where g stands now, or the point g is on its way to wait at (reserved)
      const q = g.route ? (g.hold >= 0 ? L.P[g.route.pts[g.hold]] : null) : posOf(g);
      if (q && Math.abs(q.x - p.x) < L.fw + 2 && Math.abs(q.y - p.y) < L.fh + 2) hit = true;
    });
    return hit;
  }
  function holdIndex(r, f) {
    for (let i = r.pts.length - 2; i >= 1; i--) {
      const k = r.pts[i];
      if (typeof k === 'string' && L.clear[k] && (f.hold === i || !standingNear(L.P[k], f))) return i;
    }
    return -1;
  }
  // Over the hallway label a walker keeps to the top pace, so the label is covered only briefly.
  function onLabel(f) {
    const p = posOf(f);
    if (!p || !L.hall.label.length) return false;
    const b = { x1: p.x - L.fw / 2, x2: p.x + L.fw / 2, y1: p.y - L.fh * (1 - FOOT), y2: p.y + L.fh * FOOT };
    for (const o of L.hall.label) if (hits(b, o, 0)) return true;
    return false;
  }
  // Timed walks: the pace that ends the walk at f.due, the moment the engine moves the person into the
  // room (and the headcount rises). Sets f.hold to the index of the point to wait at when early.
  function pace(f, now) {
    const r = f.route;
    const fh = L.fh;
    const vmax = Math.max(V_MAX * fh, V_MAX_PX);
    const fast = onLabel(f);
    if (!f.due) { f.hold = -1; return fast ? Math.max(f.speed, vmax) : f.speed; }
    const vnorm = V_NORM * fh, vmin = V_MIN * fh;
    const tl = (f.due - now) / 1000;
    if (tl <= 0.02 || fast) return vmax;
    const v = remaining(r) / tl;
    // Early: walk at the normal pace and wait outside the door (at a clear point) rather than dawdle.
    if (v < vnorm) {
      const hi = holdIndex(r, f);
      if (hi >= 0 && (r.i < hi || (r.i === hi && r.t === 0))) { f.hold = hi; return vnorm; }
    }
    f.hold = -1;
    return v >= vmin ? Math.min(v, vmax) : v;   // nowhere clear to wait: stroll slowly instead
  }
  function setStride(f, v) {
    // longer strides when hurrying, so a brisk walk never looks like gliding
    const fh = L ? L.fh : 27;
    const stride = fh * clamp(1.75 + (v / fh - 4) * 0.12, 1.75, 2.6);
    const sec = clamp(stride / Math.max(1, v), 0.2, 0.9);
    if (f.wkv && Math.abs(sec - f.wkv) / f.wkv < 0.12) return;
    f.wkv = sec;
    const wk = sec.toFixed(2) + 's';
    if (f.wk !== wk) { f.wk = wk; f.node.style.setProperty('--wk', wk); }
  }

  /* -------------------------------------------------------------- people */
  function targetOf(p, f) {
    if (p.zone && p.zone !== 'corridor') return { kind: 'slot', zone: p.zone, slot: p.slot | 0, key: slotKey(p.zone, p.slot) };
    if (p.to) return { kind: 'slot', zone: p.to, slot: p.to_slot | 0, key: slotKey(p.to, p.to_slot) };
    return { kind: 'hall', key: 'p:' + hallSpot(f) };
  }
  function slotKey(zone, slot) {
    const n = Math.max(1, caps[zone] | 0 || DEFAULT_CAP(zone));
    const s = ((slot | 0) % n + n) % n;
    return 'S:' + zone + ':' + s;
  }
  function hallSpot(f) {
    if (f.hall >= 0) return f.hall;
    let best = -1, bd = Infinity;
    const here = L ? posOf(f) : null;
    for (let i = 0; i < HALL_SPOTS; i++) {
      if (hallUse[i] !== undefined && hallUse[i] !== f.id) continue;
      const q = L ? L.P['p:' + i] : null;
      if (q) {
        // a narrow hallway repeats spots: never stand on (or against) somebody already pausing
        let near = false;
        for (const j in hallUse) { const o = L.P['p:' + j]; if (hallUse[j] !== f.id && o && Math.abs(o.x - q.x) < L.fw + 2) near = true; }
        if (near) continue;
      }
      // spread out from the middle of the hallway when the figure has no position yet
      const d = here && q ? Math.abs(q.x - here.x) : Math.abs(i - (HALL_SPOTS - 1) / 2) + ((f.id * 7) % HALL_SPOTS) * 0.01;
      if (d < bd) { bd = d; best = i; }
    }
    if (best < 0) best = f.id % HALL_SPOTS;
    f.hall = best; hallUse[best] = f.id;
    return best;
  }
  function freeHall(f) {
    if (f.hall >= 0 && hallUse[f.hall] === f.id) delete hallUse[f.hall];
    f.hall = -1;
  }
  function posOf(f) {
    if (f.route) {
      const r = f.route, p = pos(r.pts[r.i]), q = pos(r.pts[r.i + 1]);
      if (!p || !q) return p || q;
      return { x: p.x + (q.x - p.x) * r.t, y: p.y + (q.y - p.y) * r.t };
    }
    return pos(f.at);
  }
  function setOut(f, out) {
    if (f.out === out) return;
    f.out = out;
    f.node.classList.toggle('is-out', out);
  }
  function setAttr(f, k, v) {
    if (f.attrs[k] === v) return;
    f.attrs[k] = v;
    f.node.setAttribute(k, v);
  }

  function retarget(f, tgt, eta, now, startAt) {
    const wasHall = f.target && f.target.kind === 'hall';
    f.target = tgt;
    if (wasHall && tgt.kind !== 'hall') freeHall(f);
    f.jump = null;
    f.hold = -1; f.waiting = false;
    // A walk to a reserved slot is timed: it ends when the engine counts the person in the room.
    f.due = tgt.kind === 'slot' && eta > 0 ? now + eta * stepMs : 0;
    f.eta = f.due ? eta : 0;
    if (!L) { f.route = null; f.at = tgt.key; return; }
    if (reduced()) {
      // no walking: fade out here, fade in there (when the room's headcount rises)
      f.route = null;
      setOut(f, true);
      f.jump = { when: f.due ? Math.max(now + 190, f.due - 100) : now + 190, at: tgt.key, kill: tgt.kind === 'exit' };
      return;
    }
    const r = planRoute(locOf(f), tgt.key);
    if (!r) {
      if (!f.route || locOf(f) !== tgt.key) { f.at = tgt.key; }
      else f.at = tgt.key;
      f.route = null;
      if (tgt.kind === 'exit') { setOut(f, true); f.killAt = now + 240; }
      return;
    }
    f.route = r;
    f.speed = speedFor(tgt.kind);
    f.startAt = Math.max(f.startAt || 0, startAt || 0, 0);
    if (!(f.startAt > now)) f.startAt = 0;
    f.wkv = 0;
    setStride(f, f.due ? pace(f, Math.max(now, f.startAt)) : f.speed);
  }

  function addFig(p, now, first) {
    const node = document.createElement('div');
    node.className = 'ace-ppl-fig is-out';
    node.setAttribute('data-id', String(p.id));
    node.innerHTML = figureSVG(p.look);     // static template; only numbers picked from fixed tables
    const f = {
      id: p.id, node, target: null, at: 'X', route: null, speed: 100, startAt: 0, hall: -1,
      out: true, attrs: {}, tr: '', z: -1, x: 0, y: 0, dir: 'f', held: false, off: null, pending: null,
      removed: false, killAt: 0, jump: null, fadeInAt: 0, shakeUntil: 0, hopUntil: 0, wk: '',
      due: 0, eta: 0, hold: -1, waiting: false, wkv: 0, arrivedAt: 0,
    };
    figs.set(p.id, f);
    const walker = p.zone === 'corridor' && !!p.to;
    const known = first && !!mem.seen[p.id];
    const tgt = targetOf(p, f);
    if (walker && L && !reduced() && !known) {
      // genuinely new: appears at the entrance and walks in, a beat after the previous arrival
      const t0 = Math.max(now, lastSpawn + 340);
      lastSpawn = t0;
      f.at = 'X';
      f.startAt = t0;
      retarget(f, tgt, p.eta, now, t0);
      if (!f.route) { f.at = tgt.key; f.fadeInAt = now + 30; }
    } else if (walker && L && !reduced()) {
      // remount while somebody is on the way: put them on the route, part of the way there
      f.at = 'E';
      retarget(f, tgt, p.eta, now, 0);
      if (f.route) {
        const remaining = Math.min(f.route.len * 0.65, f.speed * Math.max(1, p.eta | 0) * stepMs / 1000);
        advance(f, Math.max(0, f.route.len - remaining), now);
      } else f.at = tgt.key;
      f.fadeInAt = now + 30;
    } else {
      f.target = tgt;
      f.at = tgt.key;
      f.fadeInAt = now + 30;
      if (walker && p.eta > 0) {
        // reduced motion: on the way, so not drawn until the room counts them
        f.due = now + p.eta * stepMs; f.eta = p.eta;
        f.fadeInAt = Math.max(now + 30, f.due - 100);
      }
    }
    root.appendChild(node);
    live.nodes += 1;
    render(f, now);
    return f;
  }
  function dropFig(f) {
    if (drag && drag.f === f) endDrag('cancel');
    if (hotFig === f) setHot(null, null);
    freeHall(f);
    if (f.node.parentNode) f.node.parentNode.removeChild(f.node);
    live.nodes -= 1;
    figs.delete(f.id);
  }
  function leave(f, now) {
    f.removed = true;
    f.pending = null;
    if (drag && drag.f === f) endDrag('cancel');
    freeHall(f);
    if (f.out && f.startAt > now) { dropFig(f); return; }        // still waiting outside: never came in
    if (!L || reduced()) { f.route = null; f.jump = null; setOut(f, true); f.killAt = now + 240; return; }
    const t0 = Math.max(now, lastLeave + 260);
    lastLeave = t0;
    f.startAt = 0;
    retarget(f, { kind: 'exit', key: 'X' }, 0, now, f.route ? 0 : t0);
  }

  function sigOf(d) {
    const pp = d.people || [];
    let s = d.tick + '|' + pp.length;
    for (let i = 0; i < pp.length; i++) {
      const p = pp[i];
      s += ';' + p.id + ',' + p.zone + ',' + p.slot + ',' + p.to + ',' + p.to_slot + ',' + p.eta;
    }
    return s;
  }

  function sync(d, comp) {
    if (destroyed) return;
    if (comp) {
      if (typeof comp.setTriggerValue === 'function') trigger = comp.setTriggerValue;
      if (comp.parentElement) owner = comp.parentElement;
    }
    if (!d || d.enabled === false) { mem.seen = {}; destroy(); return; }
    data = d;
    stepMs = +d.step_ms > 0 ? +d.step_ms : 2000;
    const cs = JSON.stringify(d.caps || {});
    if (cs !== capsSig) { capsSig = cs; caps = d.caps || {}; dirty = true; }
    const had = !!plan && root.parentNode === plan;
    const ok = attach();
    waitingForPlan = !ok;
    const s = sigOf(d);
    if (s === sig && !firstSync && had === ok) { kick(); return; }     // repeated payload: nothing to do
    sig = s;
    const now = performance.now();
    if (ok && dirty) measure();
    const people = Array.isArray(d.people) ? d.people : [];
    const seenNow = {};
    const fresh = [];
    for (let i = 0; i < people.length; i++) {
      const p = people[i];
      if (!p || p.id === undefined || p.id === null) continue;
      seenNow[p.id] = 1;
      let f = figs.get(p.id);
      if (f && f.removed) continue;                 // ids are never reused; a leaver keeps leaving
      if (!f) { fresh.push(p); continue; }
      const tgt = targetOf(p, f);
      if (f.pending) {
        // an optimistic drop is waiting for its answer
        const pd = f.pending;
        if (tgt.kind === 'slot' && tgt.zone === pd.zone && p.zone === pd.zone) f.pending = null;
        else {
          pd.n += 1;
          if (pd.n < 2 && now - pd.t0 < 1500) continue;     // an older render may still be in flight
          f.pending = null;
        }
      }
      if (!f.target || tgt.key !== f.target.key) retarget(f, tgt, p.eta, now, 0);
      else if (f.due) {
        // Same walk, fresher clock: each step's payload says how many steps are left (rerun timing jitters,
        // a tab in the background drops frames). Once the engine has them in the room, finish now.
        let due = f.due;
        if (p.zone === 'corridor' && p.to && p.eta > 0) { if (p.eta !== f.eta) { f.eta = p.eta; due = now + p.eta * stepMs; } }
        else if (p.zone !== 'corridor') { due = Math.min(due, now); f.eta = 0; }
        if (due !== f.due) {
          f.due = due;
          if (f.jump && !f.jump.kill) f.jump.when = Math.max(now + 30, due - 100);
          else if (f.fadeInAt && !f.route) f.fadeInAt = Math.max(now + 30, due - 100);
        }
      }
    }
    // New people enter one by one, the one with the fastest pace first, so nobody has to overtake on
    // the shared way in from the entrance.
    const paceOf = (p) => {
      if (!L || p.zone !== 'corridor' || !p.to || !(p.eta > 0)) return 0;
      const r = planRoute('X', slotKey(p.to, p.to_slot));
      return r ? r.len / p.eta : 0;
    };
    const paces = new Map();
    for (const p of fresh) paces.set(p, paceOf(p));
    fresh.sort((a, b) => paces.get(b) - paces.get(a) || a.id - b.id);
    for (let i = 0; i < fresh.length; i++) addFig(fresh[i], now, firstSync);
    figs.forEach((f) => { if (!seenNow[f.id] && !f.removed) leave(f, now); });
    mem.seen = seenNow;
    firstSync = false;
    if (drag && drag.active) paintCues();
    kick();
  }

  /* -------------------------------------------------------------- frame loop */
  function render(f, now) {
    if (!L) return;
    let p = posOf(f);
    if (!p) return;
    let x = p.x, y = p.y;
    const dragging = f.held && drag && drag.f === f && drag.active;
    if (dragging) { x = drag.x; y = drag.y; }
    else if (f.off) {
      const k = 1 - easeOut((now - f.off.t0) / f.off.dur);
      x += f.off.dx * k; y += f.off.dy * k;
    }
    f.x = x; f.y = y;
    const tr = 'translate3d(' + x.toFixed(1) + 'px,' + y.toFixed(1) + 'px,0)';
    if (tr !== f.tr) { f.tr = tr; f.node.style.transform = tr; }
    const r = f.route;
    const walking = !!r && !(f.startAt > now) && !f.held && !f.waiting;
    let room = '';
    if (dragging || f.off) room = '';
    else if (r) room = walking || !f.out ? r.rooms[r.i] : '';
    else if (typeof f.at === 'string' && f.at.charCodeAt(0) === 83) room = f.at.split(':')[1];
    if (r && walking) {
      const a = pos(r.pts[r.i]), b = pos(r.pts[r.i + 1]);
      if (a && b) {
        const dx = b.x - a.x, dy = b.y - a.y;
        if (Math.abs(dx) + Math.abs(dy) > 0.5) f.dir = Math.abs(dx) >= Math.abs(dy) * 0.8 ? (dx > 0 ? 'r' : 'l') : (dy > 0 ? 'f' : 'b');
      }
    }
    setAttr(f, 'data-st', dragging ? 'drag' : walking ? 'walk' : 'idle');
    setAttr(f, 'data-dir', dragging ? 'f' : f.dir);
    if (room !== f.attrs['data-room']) { if (hotFig === f) setHot(null, null); setAttr(f, 'data-room', room); }
    const z = 12 + clamp(Math.round(15 * y / L.H), 0, 16);
    if (z !== f.z) { f.z = z; f.node.style.setProperty('--z', String(z)); }
  }

  function step(f, now, dt, force) {
    let busy = false, moved = force;
    if (f.killAt) {
      if (now >= f.killAt) { dropFig(f); return false; }
      busy = true;
    }
    if (f.jump) {
      if (now >= f.jump.when) {
        f.at = f.jump.at; f.route = null; moved = true;
        if (f.jump.kill) f.killAt = now; else setOut(f, false);
        f.jump = null;
      }
      busy = true;
    }
    if (f.fadeInAt) {
      if (now >= f.fadeInAt) { f.fadeInAt = 0; if (!f.removed && !f.jump) setOut(f, false); }
      else busy = true;
    }
    if (f.route && !f.held) {
      if (!(f.startAt > now)) {
        f.startAt = 0;
        const last = f.route.i >= f.route.pts.length - 2;
        if (f.removed && last) setOut(f, true); else if (f.out && !f.jump) setOut(f, false);
        const v = pace(f, now);
        const r = f.route;
        const wait = f.hold === r.i && r.t === 0;
        if (wait !== f.waiting) { f.waiting = wait; if (wait) f.dir = 'f'; }
        if (!wait) { setStride(f, v); advance(f, v * dt / 1000, now); }
        moved = true;
      }
      busy = true;
    }
    if (f.off) {
      if (now - f.off.t0 >= f.off.dur) {
        if (f.off.shake) { f.node.classList.add('is-shake'); f.shakeUntil = now + 420; }
        f.off = null;
      }
      moved = true; busy = true;
    }
    if (f.shakeUntil) {
      if (now >= f.shakeUntil) { f.shakeUntil = 0; f.node.classList.remove('is-shake'); } else busy = true;
    }
    if (f.hopUntil) {
      if (now >= f.hopUntil) { f.hopUntil = 0; f.node.classList.remove('is-hop'); } else busy = true;
    }
    if (moved || f.held) render(f, now);
    return busy;
  }

  function frame(now) {
    raf = 0; live.raf = 0;
    if (destroyed) return;
    let dt = idle ? 16 : Math.min(64, Math.max(0, now - lastT));
    lastT = now; idle = false;
    if (waitingForPlan || (plan && (!plan.isConnected || root.parentNode !== plan))) {
      const ok = attach();
      waitingForPlan = !ok;
    }
    if (dirty) measure();                       // reads
    let all = false;
    if (needApply) { needApply = false; applyLayout(); all = true; }   // writes from here on
    let busy = false;
    if (L) figs.forEach((f) => { if (step(f, now, dt, all)) busy = true; });
    if (flashUntil) {
      if (now >= flashUntil) { flashUntil = 0; if (flashEl) flashEl.classList.remove('is-flash'); flashEl = null; }
      else busy = true;
    }
    if (busy) kick(); else idle = true;
  }

  /* -------------------------------------------------------------- hover mirror
   * A figure covers part of its room, and the pointer on a figure is not on the room. The room
   * keeps its hover look through a class (the stylesheet mirrors the :hover rules for it). */
  function setHot(el, f) {
    if (hotEl === el) { hotFig = f; return; }
    if (hotEl) hotEl.classList.remove('ace-ppl-hot');
    hotEl = el; hotFig = f;
    if (hotEl) hotEl.classList.add('ace-ppl-hot');
  }
  function figOf(t) {
    const n = t && t.closest ? t.closest('.ace-ppl-fig') : null;
    if (!n) return null;
    const id = n.getAttribute('data-id');
    let hit = null;
    figs.forEach((f) => { if (String(f.id) === id) hit = f; });
    return hit;
  }
  function onOver(e) {
    if (drag || e.pointerType !== 'mouse') return;
    const f = figOf(e.target);
    if (!f || !plan) return;
    const z = f.attrs['data-room'];
    setHot(z ? roomEl(z) : null, f);
  }
  function onOut(e) {
    if (!hotFig) return;
    const f = figOf(e.target);
    if (f && e.relatedTarget && f.node.contains(e.relatedTarget)) return;
    setHot(null, null);
  }

  /* -------------------------------------------------------------- drag and drop */
  function placeOf(p, f) {
    if (f && f.pending) return { zone: f.pending.zone, slot: f.pending.slot };
    if (p.zone && p.zone !== 'corridor') return { zone: p.zone, slot: p.slot | 0 };
    if (p.to) return { zone: p.to, slot: p.to_slot | 0 };
    return null;
  }
  function roomState(zone, id) {
    // people already there plus inbound reservations, not counting the held person's own place
    const used = {};
    let n = 0, own = null;
    const pp = (data && data.people) || [];
    for (let i = 0; i < pp.length; i++) {
      const p = pp[i], f = figs.get(p.id);
      if (p.id === id) { own = placeOf(p, f); continue; }
      const pl = placeOf(p, f);
      if (pl && pl.zone === zone) { n += 1; used[pl.slot] = 1; }
    }
    const cap = Math.max(1, caps[zone] | 0 || DEFAULT_CAP(zone));
    let slot = -1;
    if (own && own.zone === zone && !used[own.slot]) slot = own.slot;
    else for (let i = 0; i < cap; i++) if (!used[i]) { slot = i; break; }
    return { full: n >= cap || slot < 0, slot, cap, n };
  }
  function settledIn(id) {
    const f = figs.get(id);
    if (f && f.pending) return f.pending.zone;
    const pp = (data && data.people) || [];
    for (let i = 0; i < pp.length; i++) if (pp[i].id === id) return pp[i].zone !== 'corridor' ? pp[i].zone : null;
    return null;
  }
  function paintCues() {
    if (!drag) return;
    const home = settledIn(drag.f.id);
    for (const z of ZONE_IDS) {
      const c = cues[z];
      const s = z === home ? 'own' : roomState(z, drag.f.id).full ? 'full' : 'ok';
      if (c.getAttribute('data-s') !== s) c.setAttribute('data-s', s);
      c.classList.toggle('is-over', drag.over === z);
    }
  }
  function clearCues() {
    for (const z of ZONE_IDS) { cues[z].removeAttribute('data-s'); cues[z].classList.remove('is-over'); }
  }
  function roomAt(x, y) {
    if (!L) return null;
    for (const z of ZONE_IDS) {
      const r = L.rooms[z];
      if (x >= r.x1 && x <= r.x2 && y >= r.y1 && y <= r.y2) return z;
    }
    return null;
  }

  function onDown(e) {
    if (destroyed || drag || !L) return;
    if (e.isPrimary === false) return;
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    const hitNode = e.target && e.target.closest ? e.target.closest('.ace-ppl-fig') : null;
    if (!hitNode) return;
    const rr = root.getBoundingClientRect();
    const px = e.clientX - rr.left, py = e.clientY - rr.top;
    // hit areas of neighbours may overlap when the figures are small: take the nearest body
    let f = null, bd = Infinity;
    const hw = Math.max(28, L.fw) / 2 + 1, hh = Math.max(28, L.fh) + 2;
    figs.forEach((g) => {
      if (g.removed || g.out) return;
      if (Math.abs(px - g.x) > hw || py > g.y + L.fh * FOOT + 1 || py < g.y - hh) return;
      const d = Math.hypot(px - g.x, py - (g.y - L.fh * 0.5));
      if (d < bd) { bd = d; f = g; }
    });
    if (!f) return;
    drag = {
      f, pid: e.pointerId, type: e.pointerType, sx: e.clientX, sy: e.clientY, active: false,
      gx: f.x - px, gy: f.y - py, x: f.x, y: f.y, over: null, cap: f.node,
    };
    try { f.node.setPointerCapture(e.pointerId); } catch (err) { /* stale pointer id: the drag still works while over the plan */ }
    if (e.pointerType === 'mouse') e.preventDefault();     // no text selection, no focus theft
  }
  function onMove(e) {
    if (!drag || e.pointerId !== drag.pid) return;
    if (!drag.active) {
      const thr = drag.type === 'mouse' ? 4 : 7;
      if (Math.hypot(e.clientX - drag.sx, e.clientY - drag.sy) < thr) return;
      drag.active = true;
      drag.f.held = true;
      drag.f.off = null;
      setHot(null, null);
      document.body.classList.add('ace-ppl-dragging');
    }
    e.preventDefault();
    if (!L || !root.isConnected) return;
    const rr = root.getBoundingClientRect();
    const px = e.clientX - rr.left, py = e.clientY - rr.top;
    drag.x = px + drag.gx; drag.y = py + drag.gy;
    drag.px = px; drag.py = py;
    const over = roomAt(px, py);
    if (over !== drag.over || !drag.painted) { drag.over = over; drag.painted = true; paintCues(); }
    kick();
  }
  function onUp(e) {
    if (!drag || e.pointerId !== drag.pid) return;
    const now = performance.now();
    swallowClickUntil = now + 400;
    if (!drag.active) {
      // a tap: select nothing, just a small hop
      const f = drag.f;
      endDrag('tap');
      if (!reduced() && !f.removed) { f.node.classList.add('is-hop'); f.hopUntil = now + 380; kick(); }
      return;
    }
    if (L && root.isConnected) {
      const rr = root.getBoundingClientRect();
      drag.px = e.clientX - rr.left; drag.py = e.clientY - rr.top;
      drag.x = drag.px + drag.gx; drag.y = drag.py + drag.gy;
      drag.over = roomAt(drag.px, drag.py);
    }
    endDrag('drop');
  }
  function onCancel(e) {
    if (!drag || e.pointerId !== drag.pid) return;
    endDrag('cancel');
  }
  function endDrag(why) {
    const d = drag;
    if (!d) return;
    drag = null;
    const f = d.f, now = performance.now();
    try { if (d.cap.hasPointerCapture && d.cap.hasPointerCapture(d.pid)) d.cap.releasePointerCapture(d.pid); } catch (err) { /* already released */ }
    document.body.classList.remove('ace-ppl-dragging');
    clearCues();
    f.held = false;
    if (!d.active || !figs.has(f.id)) { kick(); return; }
    const calm = reduced();
    const back = (shake) => {
      const p = posOf(f);
      if (p && !calm) f.off = { dx: d.x - p.x, dy: d.y - p.y, t0: now, dur: 300, shake };
    };
    const zone = why === 'drop' ? d.over : null;
    const home = settledIn(f.id);
    if (why !== 'drop' || f.removed) back(false);
    else if (!zone) back(true);
    else if (zone === home) back(false);                      // put down where they already are
    else {
      const st = roomState(zone, f.id);
      if (st.full) {
        back(true);
        flashEl = cues[zone]; flashEl.classList.add('is-flash'); flashUntil = now + 650;
      } else {
        let sent = false;
        mem.seq += 1;
        try {
          if (typeof trigger === 'function') { trigger('event', { type: 'move', id: f.id, to: zone, seq: mem.seq, cid: mem.cid }); sent = true; }
        } catch (err) { sent = false; }
        if (!sent) back(true);
        else {
          // optimistic: stand in a free slot now; the next payload is the truth
          const key = 'S:' + zone + ':' + st.slot;
          if (f.target && f.target.kind === 'hall') freeHall(f);
          f.target = { kind: 'slot', zone, slot: st.slot, key };
          f.route = null; f.jump = null; f.startAt = 0; f.due = 0; f.hold = -1; f.waiting = false;
          f.at = key; f.dir = 'f';
          f.pending = { zone, slot: st.slot, t0: now, n: 0 };
          const p = pos(key);
          if (p && !calm) f.off = { dx: d.x - p.x, dy: d.y - p.y, t0: now, dur: 260, shake: false };
        }
      }
    }
    render(f, now);
    kick();
  }

  /* -------------------------------------------------------------- lifecycle */
  function destroy() {
    if (destroyed) return;
    if (drag) endDrag('cancel');
    destroyed = true;
    setHot(null, null);
    for (let i = 0; i < listeners.length; i++) {
      const l = listeners[i];
      l[0].removeEventListener(l[1], l[2], l[3]);
      live.listeners -= 1;
    }
    listeners.length = 0;
    if (ro) { ro.disconnect(); ro = null; live.observers -= 1; }
    if (mo) { mo.disconnect(); mo = null; live.observers -= 1; }
    if (raf) { cancelAnimationFrame(raf); raf = 0; }
    live.raf = 0;
    document.body.classList.remove('ace-ppl-dragging');
    figs.forEach((f) => { live.nodes -= 1; });
    figs.clear();
    if (root) { if (root.parentNode) root.parentNode.removeChild(root); live.nodes -= 1; root = null; }
    plan = null; L = null; data = null;
    live.instances -= 1;
    if (window[NS] === api) { try { delete window[NS]; } catch (err) { window[NS] = undefined; } }
  }

  const api = {
    v: VERSION,
    sync,
    destroy,
    get owner() { return owner; },
    // Read-only snapshot for tests and troubleshooting.
    debug() {
      const out = {
        v: VERSION, ready: !!L, attached: !!plan && !!root && root.parentNode === plan, running: !!raf,
        fh: L ? L.fh : 0, fw: L ? L.fw : 0, cid: mem.cid, seq: mem.seq, live: Object.assign({}, live),
        dragging: !!(drag && drag.active), figs: [], rooms: {}, nodes: {}, hall: L ? L.hall : null,
      };
      figs.forEach((f) => {
        out.figs.push({
          id: f.id, x: f.x, y: f.y, st: f.attrs['data-st'], dir: f.attrs['data-dir'], room: f.attrs['data-room'] || '',
          target: f.target ? f.target.key : null, moving: !!f.route, held: f.held, pending: !!f.pending,
          removed: f.removed, out: f.out, at: typeof f.at === 'string' ? f.at : 'mid',
          route: f.route ? f.route.pts.map((k) => (typeof k === 'string' ? k : '~' + k.a + '|' + k.b)) : null,
          seg: f.route ? f.route.i : -1, wait: !!f.waiting, due: f.due || 0, arrivedAt: f.arrivedAt || 0,
        });
      });
      if (L) {
        for (const z of ZONE_IDS) {
          const r = L.rooms[z];
          out.rooms[z] = { x1: r.x1, y1: r.y1, x2: r.x2, y2: r.y2, cap: r.cap, slots: r.slots, cramped: r.cramped, door: r.door, fit: r.fit, gap: r.gap };
        }
        out.nodes = L.P;
        out.doors = L.doors;
        out.clear = L.clear;
      }
      return out;
    },
  };

  buildRoot();
  if (typeof ResizeObserver === 'function') { ro = new ResizeObserver(flushLayout); live.observers += 1; }
  if (typeof MutationObserver === 'function') {
    // Streamlit replaces the HTML inside every room on each rerun (new numbers, new widths) and may
    // replace or remove the plan itself on a view switch.
    mo = new MutationObserver((recs) => {
      if (destroyed) return;
      if (!plan || !plan.isConnected || root.parentNode !== plan) { waitingForPlan = true; if (drag) endDrag('cancel'); kick(); return; }
      for (let i = 0; i < recs.length; i++) {
        const t = recs[i].target;
        if (t === root || root.contains(t)) continue;
        if (plan.contains(t)) { markDirty(); return; }
      }
    });
    mo.observe(document.body, { childList: true, subtree: true, characterData: true });
    live.observers += 1;
  }
  listen(window, 'resize', markDirty);
  // The click that can follow a drag or a tap must never select the room underneath.
  listen(window, 'click', (e) => {
    if (performance.now() > swallowClickUntil) return;
    swallowClickUntil = 0;
    if (plan && e.target && plan.contains(e.target)) { e.stopPropagation(); e.preventDefault(); }
  }, true);
  listen(window, 'blur', () => { if (drag && drag.type !== 'mouse') endDrag('cancel'); });
  if (document.fonts && document.fonts.addEventListener) listen(document.fonts, 'loadingdone', markDirty);
  return api;
}

export default function acePeople(component) {
  const c = component || {};
  const d = c.data;
  let inst = window[NS];
  if (inst && inst.v !== VERSION) { inst.destroy(); inst = null; }
  if (!d || d.enabled === false) {
    if (inst) inst.sync(d, c);          // destroys itself
    return function () {};
  }
  if (!inst) inst = window[NS] = singleton();
  inst.sync(d, c);
  const mine = c.parentElement || null;
  // Called by Streamlit only when the component unmounts (view switch, simulation off).
  return function cleanup() {
    const cur = window[NS];
    if (cur && (!mine || !cur.owner || cur.owner === mine)) cur.destroy();
  };
}
