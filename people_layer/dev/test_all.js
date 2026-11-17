/* Automated checks for the people layer, against the harness. Run: node people_layer/dev/test_all.js */
const { chromium, open, dbg } = require('./lib');
const results = [];
let cur = '';
const ok = (cond, msg, extra) => { results.push({ t: cur, ok: !!cond, msg, extra }); if (!cond) console.log('  FAIL [' + cur + '] ' + msg + (extra !== undefined ? ' :: ' + JSON.stringify(extra) : '')); };
const info = (msg) => console.log('  · ' + msg);
const sleep = (page, ms) => page.waitForTimeout(ms);
const P = (id, zone, slot, more) => Object.assign({ id, zone, slot }, more || {});
const W = (id, to, to_slot, eta) => ({ id, zone: 'corridor', slot: -1, to, to_slot, eta: eta || 2 });
const render = (page, people, tick) => page.evaluate(([p, t]) => { if (p) H.people = p; if (t !== undefined) H.tick = t; H.replaceRoomHTML(); H.render(); }, [people, tick]);
const settle = async (page, max = 15000) => {
  const t0 = Date.now();
  while (Date.now() - t0 < max) { const d = await dbg(page); if (d && !d.running && d.figs.every(f => !f.moving)) return d; await sleep(page, 100); }
  return dbg(page);
};
const figClient = (page, id) => page.evaluate((id) => { const d = __acePeople.debug(); const f = d.figs.find(x => x.id === id); const r = document.querySelector('.ace-ppl-root').getBoundingClientRect(); return { x: r.left + f.x, y: r.top + f.y - d.fh * 0.5, fx: f.x, fy: f.y }; }, id);
const roomClient = (page, zone, fx = 0.3, fy = 0.5) => page.evaluate(([z, fx, fy]) => { const b = document.querySelector('.st-key-clk_room_' + z).getBoundingClientRect(); return { x: b.left + b.width * fx, y: b.top + b.height * fy }; }, [zone, fx, fy]);
const dragTo = async (page, from, to, steps = 8) => { await page.mouse.move(from.x, from.y); await page.mouse.down(); await page.mouse.move(from.x + 6, from.y + 3, { steps: 2 }); await page.mouse.move(to.x, to.y, { steps }); };
const sampler = (page) => page.evaluate(() => { window.S = { rows: [], on: true }; const loop = () => { if (!S.on || !window.__acePeople) return; const d = __acePeople.debug(); S.rows.push({ t: performance.now(), f: d.figs.map(f => ({ id: f.id, x: f.x, y: f.y, st: f.st, out: f.out, room: f.room })) }); requestAnimationFrame(loop); }; loop(); });
const stopSampler = (page) => page.evaluate(() => { S.on = false; return S.rows; });
const inRoom = (d, x, y, pad = 0.5) => Object.keys(d.rooms).filter(z => { const r = d.rooms[z]; return x > r.x1 + pad && x < r.x2 - pad && y > r.y1 + pad && y < r.y2 - pad; });

const full = () => { const o = []; let id = 1; const caps = { office: 2, meeting_room: 3, loft: 3 }; for (const z of ['office_1', 'office_2', 'office_3', 'office_4', 'office_5', 'office_6', 'loft', 'meeting_room_1', 'meeting_room_2', 'meeting_room_3', 'meeting_room_4', 'meeting_room_5', 'meeting_room_6']) { const c = caps[z.replace(/_\d$/, '')]; for (let i = 0; i < c; i++) o.push(P(id++, z, i)); } return o; };

async function tFidelity(browser) {
  cur = 'harness fidelity';
  const { ctx, page, errors } = await open({ browser });
  const m = await page.evaluate(() => { const pr = document.querySelector('.st-key-bp_plan').getBoundingClientRect(); const o = { plan: [pr.width, pr.height] }; document.querySelectorAll('[class*="st-key-clk_room_"]').forEach(r => { const b = r.getBoundingClientRect(); o[r.className.match(/clk_room_(\w+)/)[1]] = [b.width, b.height]; }); const h = document.querySelector('.ace-hall').getBoundingClientRect(); o.hall = [h.width, h.height]; const cs = getComputedStyle(document.querySelector('.st-key-clkbtn_room_loft')); o.btnZ = cs.zIndex; return o; });
  const near = (a, b) => Math.abs(a[0] - b[0]) <= 1.5 && Math.abs(a[1] - b[1]) <= 1.5;
  ok(near(m.plan, [817, 578]), 'plan 817x578', m.plan); ok(near(m.office_1, [398, 92]), 'office 398x92', m.office_1); ok(near(m.office_3, [115, 366]), 'side office 115x366', m.office_3);
  ok(near(m.loft, [560, 150]), 'loft 560x150', m.loft); ok(near(m.meeting_room_1, [183, 86]), 'meeting room 183x86', m.meeting_room_1); ok(Math.abs(m.hall[0] - 560) < 1.5 && Math.abs(m.hall[1] - 16) < 2.5, 'hall 560x16 (+-2)', m.hall); ok(m.btnZ === '8', 'room button z-index 8');
  await page.evaluate(() => H.setZoom(0.7)); await sleep(page, 100);
  const m7 = await page.evaluate(() => { const b = document.querySelector('.st-key-clk_room_meeting_room_1').getBoundingClientRect(); return [b.width, b.height]; });
  ok(near(m7, [183, 60]), 'meeting room 183x60 at 70%', m7);
  await ctx.close();
  const ph = await open({ browser, phone: true });
  const mp = await ph.page.evaluate(() => { const g = (z) => { const b = document.querySelector('.st-key-clk_room_' + z).getBoundingClientRect(); return [b.width, b.height]; }; return { o3: g('office_3'), mr: g('meeting_room_1'), nameHidden: getComputedStyle(document.querySelector('.st-key-clk_room_meeting_room_1 .ace-room-name')).display }; });
  ok(Math.abs(mp.o3[0] - 32) <= 1.5, 'phone side office 32 wide', mp.o3); ok(near(mp.mr, [71, 70]), 'phone meeting room 71x70', mp.mr); ok(mp.nameHidden === 'none', 'phone room names hidden');
  ok(errors.length === 0 && ph.errors.length === 0, 'no console errors', errors.concat(ph.errors));
  await ph.ctx.close();
}

async function tReconcile(browser) {
  cur = 'one node per id across 50 renders';
  const { ctx, page, errors } = await open({ browser });
  await page.evaluate(() => { for (let i = 0; i < 14; i++) H.sim.add(); H.render(); });
  await page.evaluate(() => { window.TAGS = new Map(); document.querySelectorAll('.ace-ppl-fig').forEach(n => TAGS.set(n.getAttribute('data-id'), n)); });
  let bad = 0, dup = 0;
  for (let i = 0; i < 50; i++) {
    const r = await page.evaluate((i) => { H.sim.step(); if (i % 9 === 4) H.sim.add(); H.replaceRoomHTML(); H.render(); if (i % 3 === 0) H.render(); let bad = 0, dup = 0; const seen = {}; document.querySelectorAll('.ace-ppl-fig').forEach(n => { const id = n.getAttribute('data-id'); if (seen[id]) dup++; seen[id] = 1; if (TAGS.has(id)) { if (TAGS.get(id) !== n) bad++; } else TAGS.set(id, n); }); H.people.forEach(p => { if (!seen[p.id]) bad++; }); return { bad, dup, n: Object.keys(seen).length, pop: H.people.length }; }, i);
    bad += r.bad; dup += r.dup; if (i === 49) { ok(r.n === r.pop, 'node count equals population after 50 renders', r); info('population ' + r.pop + ', nodes ' + r.n); }
    await sleep(page, 60);
  }
  ok(bad === 0, 'every id kept its original DOM node (replaced or missing: ' + bad + ')'); ok(dup === 0, 'no duplicate nodes per id');
  ok(errors.length === 0, 'no console errors', errors);
  await ctx.close();
}

async function tRepeat(browser) {
  cur = 'repeated payload is a no-op';
  const { ctx, page, errors } = await open({ browser });
  await render(page, [P(1, 'office_1', 0)], 1); await settle(page);
  await render(page, [W(1, 'office_6', 0, 3)], 2); await sleep(page, 900);
  const a = await page.evaluate(() => { const n = document.querySelector('.ace-ppl-fig[data-id="1"]'); const an = n.querySelector('.la').getAnimations()[0]; const f = __acePeople.debug().figs[0]; window.AN = an; return { t: an.currentTime, x: f.x, y: f.y, route: f.route.join('>'), seg: f.seg, st: f.st }; });
  ok(a.st === 'walk', 'figure is walking', a.st);
  const b = await page.evaluate(() => { for (let i = 0; i < 5; i++) { H.replaceRoomHTML(); H.render(); } const n = document.querySelector('.ace-ppl-fig[data-id="1"]'); const an = n.querySelector('.la').getAnimations()[0]; const f = __acePeople.debug().figs[0]; return { same: an === window.AN, t: an.currentTime, x: f.x, y: f.y, route: f.route.join('>'), seg: f.seg }; });
  ok(b.same && b.t >= a.t, 'walk-cycle animation object not restarted', [a.t, b.t, b.same]); ok(b.route === a.route, 'route unchanged'); ok(Math.hypot(b.x - a.x, b.y - a.y) < 12, 'position continuous across repeated renders', [a.x, a.y, b.x, b.y]);
  await sleep(page, 400);
  const c = await page.evaluate(() => { const an = document.querySelector('.ace-ppl-fig[data-id="1"] .la').getAnimations()[0]; return { same: an === window.AN, t: an.currentTime }; });
  ok(c.same && c.t > b.t, 'animation keeps running after the repeats');
  // same people, different tick (eta counts down): still the same walk
  await render(page, [W(1, 'office_6', 0, 2)], 3);
  const e = await page.evaluate(() => __acePeople.debug().figs[0].route.join('>'));
  ok(e === a.route, 'eta countdown does not re-plan the walk');
  const d = await settle(page);
  ok(d.figs[0].at === 'S:office_6:0', 'arrives at the reserved slot', d.figs[0].at);
  ok(errors.length === 0, 'no console errors', errors);
  await ctx.close();
}

async function tWalks(browser) {
  cur = 'walks stay on the waypoint graph';
  const { ctx, page, errors } = await open({ browser });
  const zones = ['office_1', 'office_2', 'office_3', 'office_4', 'office_5', 'office_6', 'loft', 'meeting_room_1', 'meeting_room_2', 'meeting_room_3', 'meeting_room_4', 'meeting_room_5', 'meeting_room_6'];
  let people = zones.map((z, i) => P(i + 1, z, 0));
  await render(page, people, 1); await settle(page);
  let viol = 0, samples = 0, offGraph = 0, maxOff = 0, tele = 0, moon = 0;
  for (let round = 0; round < 4; round++) {
    // everybody moves to the room (round+3) places further on: all 13 origin/destination pairs differ each round
    const shift = [3, 5, 6, 8][round];
    const from = people.map(p => p.zone);
    const walk = people.map((p, i) => W(p.id, zones[(zones.indexOf(from[i]) + shift) % 13], 1, 1 + (i % 3)));
    await sampler(page);
    await render(page, walk, 10 + round);
    const d0 = await dbg(page);
    const edges = []; // every graph segment actually planned
    d0.figs.forEach(f => { for (let i = 0; i < f.route.length - 1; i++) edges.push([f.id, f.route[i], f.route[i + 1]]); });
    await settle(page, 25000);
    const rows = await stopSampler(page);
    const d = await dbg(page);
    const prev = {};
    rows.forEach(row => row.f.forEach(s => {
      samples++;
      const allowed = [from[s.id - 1], walk[s.id - 1].to];
      const inside = inRoom(d, s.x, s.y);
      if (inside.some(z => !allowed.includes(z))) viol++;
      // distance to the nearest segment of this figure's own route
      let best = 1e9;
      edges.filter(e => e[0] === s.id).forEach(e => { const a = d.nodes[e[1]], b = d.nodes[e[2]]; if (!a || !b) return; const vx = b.x - a.x, vy = b.y - a.y, L2 = vx * vx + vy * vy || 1; const t = Math.max(0, Math.min(1, ((s.x - a.x) * vx + (s.y - a.y) * vy) / L2)); best = Math.min(best, Math.hypot(s.x - a.x - vx * t, s.y - a.y - vy * t)); });
      if (best > 1.5) { offGraph++; if (offGraph < 4) console.log('   off', round, s, best.toFixed(1), edges.filter(e => e[0] === s.id).map(e => e[1]).join('>')); } maxOff = Math.max(maxOff, best);
      const p = prev[s.id]; if (p) { const step = Math.hypot(s.x - p.x, s.y - p.y), dtm = row.t - p.t; if (step > 0.22 * dtm + 6) tele++; }
      prev[s.id] = { x: s.x, y: s.y, t: row.t };
    }));
    people = walk.map(w => P(w.id, w.to, 1));
    await render(page, people, 20 + round); const dd = await settle(page);
    ok(dd.figs.every(f => f.at === 'S:' + people[f.id - 1].zone + ':1'), 'round ' + round + ': all 13 arrived at their slot');
  }
  info(samples + ' position samples over 52 walks; max distance from own route ' + maxOff.toFixed(2) + ' px');
  ok(viol === 0, 'never inside a room other than origin or destination (violations ' + viol + ')');
  ok(offGraph === 0, 'every sample lies on the planned route (off: ' + offGraph + ')');
  ok(tele === 0, 'no teleport: per-frame step bounded by walking speed (jumps ' + tele + ')');
  // facing: never walks backwards
  await sampler(page);
  await render(page, [...people.slice(1), W(1, 'office_2', 0, 3)], 40);
  let back = 0, n = 0;
  for (let i = 0; i < 40; i++) { const r = await page.evaluate(() => { const f = __acePeople.debug().figs.find(x => x.id === 1); return { x: f.x, y: f.y, dir: f.dir, st: f.st }; }); await sleep(page, 70); const r2 = await page.evaluate(() => { const f = __acePeople.debug().figs.find(x => x.id === 1); return { x: f.x, y: f.y, dir: f.dir, st: f.st }; }); if (r.st !== 'walk' || r2.st !== 'walk' || r.dir !== r2.dir) continue; const dx = r2.x - r.x, dy = r2.y - r.y; if (Math.hypot(dx, dy) < 2) continue; n++; if ((r.dir === 'r' && dx < 0) || (r.dir === 'l' && dx > 0) || (r.dir === 'f' && dy < 0) || (r.dir === 'b' && dy > 0)) back++; }
  await stopSampler(page);
  ok(n > 5 && back === 0, 'faces the direction of travel (checked ' + n + ' steps, backwards ' + back + ')');
  ok(errors.length === 0, 'no console errors', errors);
  await ctx.close();
}

/* Arrival is timed to the engine: a walk to a reserved slot ends eta * step_ms after the departure payload
 * (when the engine counts the person in the room), within +-300 ms. The routes are the longest the engine
 * can give for each eta (its own eta rule, people_sim._eta_from), from a room, from the hallway and from the
 * entrance, measured on the layer's own route graph. Payloads arrive every 2 s with eta counting down. */
const ZXY = { office_1: [2.5, 1], office_2: [6.5, 1], office_3: [1, 3.5], office_4: [8, 3.5], office_5: [2.5, 6], office_6: [6.5, 6], loft: [4.5, 2], meeting_room_1: [2.5, 3], meeting_room_2: [4.5, 3], meeting_room_3: [6.5, 3], meeting_room_4: [2.5, 5], meeting_room_5: [4.5, 5], meeting_room_6: [6.5, 5] };
const engineEta = (a, b) => { const d = Math.abs(a[0] - b[0]) + Math.abs(a[1] - b[1]); return d <= 3 ? 1 : d <= 6 ? 2 : 3; };
async function longestRoutes(page) {
  // route length of every (origin kind, destination, eta) the engine can produce, on the current layout
  return page.evaluate(({ ZXY, ENT, HALL }) => {
    const eta = (a, b) => { const d = Math.abs(a[0] - b[0]) + Math.abs(a[1] - b[1]); return d <= 3 ? 1 : d <= 6 ? 2 : 3; };
    const cap = (z) => (z.startsWith('office') ? 2 : 3);
    const Z = Object.keys(ZXY); let id = 5000; const best = {};
    const len = (route) => { const d = __acePeople.debug(); let L = 0; for (let i = 0; i < route.length - 1; i++) { const a = d.nodes[route[i]], b = d.nodes[route[i + 1]]; if (a && b) L += Math.hypot(a.x - b.x, a.y - b.y); } return L; };
    const pay = (pp) => H.render(H.payload(pp, ++H.tick));
    for (const from of [...Z, 'entrance', 'hallway']) for (const to of Z) {
      if (from === to) continue;
      const e = eta(from === 'entrance' ? ENT : from === 'hallway' ? HALL : ZXY[from], ZXY[to]);
      const kind = from === 'entrance' || from === 'hallway' ? from : 'room';
      for (let s1 = 0; s1 < (kind === 'room' ? cap(from) : 1); s1++) for (let s2 = 0; s2 < cap(to); s2++) {
        const i = id++;
        if (kind === 'entrance') pay([{ id: i, zone: 'corridor', slot: -1, to, to_slot: s2, eta: e }]);
        else if (kind === 'hallway') { pay([{ id: i, zone: 'corridor', slot: -1, to: null, to_slot: -1, eta: 0 }]); pay([{ id: i, zone: 'corridor', slot: -1, to, to_slot: s2, eta: e }]); }
        else { pay([{ id: i, zone: from, slot: s1 }]); pay([{ id: i, zone: 'corridor', slot: -1, to, to_slot: s2, eta: e }]); }
        const f = __acePeople.debug().figs.find(x => x.id === i);
        if (!f || !f.route) continue;
        const k = kind + ':' + e, l = len(f.route);
        if (!best[k] || l > best[k].len) best[k] = { kind, eta: e, from, to, s1, s2, len: l };
      }
    }
    H.render(H.payload([], ++H.tick));
    return { best, fh: __acePeople.debug().fh, plan: document.querySelector('.st-key-bp_plan').getBoundingClientRect().width };
  }, { ZXY, ENT: [4.5, 6.6], HALL: [4.5, 4.0] });
}
async function tTiming(browser) {
  cur = 'arrival time follows eta';
  for (const [label, opts] of [['harness 1600 (plan 817)', {}], ['1920 no side panel (plan ~1590)', { w: 1920, noside: true }], ['phone 390', { phone: true }]]) {
    const { ctx, page, errors } = await open(Object.assign({ browser }, opts));
    const lr = await longestRoutes(page);
    await settle(page, 20000); await page.evaluate(() => { H.unmount(); H.buildView(); });
    const cases = Object.values(lr.best).sort((a, b) => a.eta - b.eta || a.kind.localeCompare(b.kind));
    const vmax = Math.max(11 * lr.fh, 190);
    // all walks of one eta start together (one payload), then the engine's countdown payloads every 2 s
    for (const e of [1, 2, 3]) {
      const cs = cases.filter(c => c.eta === e); if (!cs.length) continue;
      const start = cs.map((c, i) => c.kind === 'room' ? P(101 + i, c.from, c.s1) : c.kind === 'hallway' ? { id: 101 + i, zone: 'corridor', slot: -1, to: null, to_slot: -1, eta: 0 } : null).filter(Boolean);
      await page.evaluate(() => { H.unmount(); H.buildView(); });
      await render(page, start, 1); await settle(page, 20000);
      const walk = (left) => cs.map((c, i) => ({ id: (c.kind === 'entrance' ? 201 : 101) + i, zone: 'corridor', slot: -1, to: c.to, to_slot: c.s2, eta: left }));
      const t0 = await page.evaluate((pp) => { H.render(H.payload(pp, 10)); return performance.now(); }, walk(e));
      for (let k = 1; k <= e; k++) {
        await page.evaluate(([t0, k]) => new Promise(r => setTimeout(r, Math.max(0, t0 + k * 2000 - performance.now()))), [t0, k]);
        await page.evaluate((pp) => H.render(H.payload(pp, 10 + 1)), k < e ? walk(e - k) : cs.map((c, i) => P((c.kind === 'entrance' ? 201 : 101) + i, c.to, c.s2)));
      }
      const d = await settle(page, 15000);
      cs.forEach((c, i) => {
        const f = d.figs.find(x => x.id === (c.kind === 'entrance' ? 201 : 101) + i);
        const dev = f.arrivedAt - t0 - e * 2000;
        const need = c.len / (e * 2);
        info(label + ': eta ' + e + ' ' + c.kind + ' ' + c.from + ' -> ' + c.to + ' ' + Math.round(c.len) + ' px (needs ' + Math.round(need) + ' px/s = ' + (need / lr.fh).toFixed(1) + ' fh/s; cap ' + Math.round(vmax) + '): arrived ' + (dev >= 0 ? '+' : '') + Math.round(dev) + ' ms');
        if (need <= vmax * 0.97) ok(Math.abs(dev) <= 300, label + ': eta ' + e + ' longest ' + c.kind + ' route arrives within 300 ms of eta x 2 s', Math.round(dev));
        else ok(dev > -300 && dev <= (c.len / vmax - e * 2) * 1000 + 300, label + ': eta ' + e + ' ' + c.kind + ' route longer than a brisk walk allows: as early as possible at the top pace', [Math.round(dev), Math.round(need)]);
        ok(f.at === 'S:' + c.to + ':' + c.s2, label + ': eta ' + e + ' ' + c.kind + ' walker reached its slot');
      });
    }
    ok(errors.length === 0, label + ': no console errors', errors);
    await ctx.close();
  }
}

async function tAddRemove(browser) {
  cur = 'add, remove, hallway pause';
  const { ctx, page, errors } = await open({ browser });
  await render(page, [P(1, 'office_1', 0)], 1); await settle(page);
  // five new people in one payload
  const news = [W(2, 'office_2', 0, 3), W(3, 'loft', 0, 2), W(4, 'meeting_room_1', 0, 2), W(5, 'office_5', 0, 1), W(6, 'meeting_room_5', 0, 2)];
  await sampler(page);
  await render(page, [P(1, 'office_1', 0), ...news], 2);
  const d0 = await dbg(page);
  ok(d0.figs.filter(f => f.id > 1).every(f => f.route && f.route[0] === 'X' && f.route[1] === 'E'), 'new ids start at the entrance');
  await sleep(page, 2600);
  const rows = await stopSampler(page);
  // first frame at which each one is visible and moving
  const first = {}; rows.forEach(r => r.f.forEach(s => { if (s.id > 1 && !s.out && first[s.id] === undefined) first[s.id] = r.t; }));
  const ts = Object.values(first).sort((a, b) => a - b); const gaps = ts.slice(1).map((t, i) => t - ts[i]);
  ok(ts.length === 5 && gaps.every(g => g > 200), 'arrivals are staggered (gaps ms: ' + gaps.map(g => Math.round(g)).join(', ') + ')');
  let minSep = 1e9; rows.forEach(r => { const v = r.f.filter(s => s.id > 1 && !s.out); for (let i = 0; i < v.length; i++) for (let j = i + 1; j < v.length; j++) minSep = Math.min(minSep, Math.hypot(v[i].x - v[j].x, v[i].y - v[j].y)); });
  ok(minSep > 8, 'walk-in figures never stack exactly (min separation ' + minSep.toFixed(1) + ' px)');
  await settle(page, 20000);
  // hallway pause
  await render(page, [P(1, 'office_1', 0), { id: 2, zone: 'corridor', slot: -1, to: null, to_slot: -1, eta: 0 }, { id: 3, zone: 'corridor', slot: -1, to: null, to_slot: -1, eta: 0 }, P(4, 'meeting_room_1', 0), P(5, 'office_5', 0), P(6, 'meeting_room_5', 0)], 3);
  const dh = await settle(page, 20000);
  const h2 = dh.figs.find(f => f.id === 2), h3 = dh.figs.find(f => f.id === 3);
  ok(/^p:\d$/.test(h2.at) && /^p:\d$/.test(h3.at) && h2.at !== h3.at, 'pausers park at two different hallway spots', [h2.at, h3.at]);
  ok(Math.abs(h2.y - dh.hall.y) < 1 && h2.y > dh.hall.y1 && h2.y < dh.hall.y2 && inRoom(dh, h2.x, h2.y).length === 0, 'parked inside the hallway band');
  ok(Math.abs(h2.x - h3.x) > dh.fw, 'parked figures do not overlap');
  // remove three at once (ids 4,5,6 vanish)
  await sampler(page);
  await render(page, [P(1, 'office_1', 0), { id: 2, zone: 'corridor', slot: -1, to: null, to_slot: -1, eta: 0 }, { id: 3, zone: 'corridor', slot: -1, to: null, to_slot: -1, eta: 0 }], 4);
  const dr = await dbg(page);
  ok(dr.figs.filter(f => f.id >= 4).every(f => f.removed && f.route && f.route[f.route.length - 1] === 'X'), 'removed ids walk to the entrance');
  ok(dr.figs.length === 6, 'removed figures are still on screen while leaving');
  await settle(page, 20000); await sleep(page, 400);
  const rows2 = await stopSampler(page);
  const da = await dbg(page);
  ok(da.figs.length === 3 && (await page.locator('.ace-ppl-fig').count()) === 3, 'leavers are removed from the DOM at the entrance', da.figs.length);
  const lastSeen = {}; rows2.forEach(r => r.f.forEach(s => { if (s.id >= 4) lastSeen[s.id] = s; }));
  ok(Object.values(lastSeen).every(s => Math.abs(s.x - da.nodes.X.x) < 2 && s.y > da.rooms.office_5.y2), 'they left through the entrance point');
  // rapid + then − before arrival: the walker turns round
  await render(page, [P(1, 'office_1', 0), W(7, 'office_2', 0, 3)], 5); await sleep(page, 1500);
  await render(page, [P(1, 'office_1', 0)], 6);
  const dt = await dbg(page); const f7 = dt.figs.find(f => f.id === 7);
  ok(f7 && f7.removed && f7.route[0].startsWith('~'), 'a walker removed mid-way turns round from where it is', f7 && f7.route);
  await settle(page, 20000); await sleep(page, 400);
  ok((await dbg(page)).figs.length === 1, 'and is removed');
  ok(errors.length === 0, 'no console errors', errors);
  await ctx.close();
}

async function tDrag(browser) {
  cur = 'drag and drop';
  const { ctx, page, errors } = await open({ browser });
  const base = [P(1, 'office_1', 0), P(2, 'meeting_room_1', 0), P(3, 'meeting_room_1', 1), P(4, 'meeting_room_1', 2), P(5, 'office_2', 0), W(6, 'office_2', 1, 3)];
  await render(page, base, 1); await sleep(page, 300);
  await page.evaluate(() => { H.events.length = 0; H.clicks.length = 0; });
  // 1. valid drop
  let from = await figClient(page, 1), to = await roomClient(page, 'office_5', 0.5, 0.5);
  await dragTo(page, from, to);
  const mid = await page.evaluate(() => ({ st: document.querySelector('.ace-ppl-fig[data-id="1"]').getAttribute('data-st'), body: document.body.classList.contains('ace-ppl-dragging'), cue: document.querySelector('.ace-ppl-cue[data-cue="office_5"]').getAttribute('data-s'), over: document.querySelector('.ace-ppl-cue[data-cue="office_5"]').classList.contains('is-over'), full: document.querySelector('.ace-ppl-cue[data-cue="meeting_room_1"]').getAttribute('data-s'), full2: document.querySelector('.ace-ppl-cue[data-cue="office_2"]').getAttribute('data-s'), own: document.querySelector('.ace-ppl-cue[data-cue="office_1"]').getAttribute('data-s') }));
  ok(mid.st === 'drag' && mid.body, 'figure is held'); ok(mid.cue === 'ok' && mid.over, 'valid room highlighted under the pointer'); ok(mid.full === 'full', 'full room (3/3) marked invalid'); ok(mid.full2 === 'full', 'room full by reservation (1 + 1 inbound of 2) marked invalid'); ok(mid.own === 'own', 'own room marked neutral');
  const held = await figClient(page, 1); ok(Math.abs(held.x - to.x) < 14 && Math.abs(held.y - to.y) < 30, 'held figure is under the pointer');
  await page.mouse.up(); await sleep(page, 500);
  let ev = await page.evaluate(() => ({ events: H.events.slice(), clicks: H.clicks.slice(), cid: __acePeople.debug().cid }));
  ok(ev.events.length === 1, 'exactly one event', ev.events.length);
  const e = ev.events[0] || {}; ok(e.name === 'event' && e.value && e.value.type === 'move' && e.value.id === 1 && e.value.to === 'office_5' && e.value.seq === 1 && typeof e.value.cid === 'string' && e.value.cid === ev.cid && Object.keys(e.value).sort().join() === 'cid,id,seq,to,type', 'event is well formed', e);
  ok(ev.clicks.length === 0, 'no click reached a room button', ev.clicks);
  let d = await dbg(page); let f1 = d.figs.find(f => f.id === 1);
  ok(f1.at === 'S:office_5:0' && f1.pending && !f1.moving, 'placed optimistically in a free slot', f1);
  ok(!(await page.evaluate(() => document.body.classList.contains('ace-ppl-dragging') || !!document.querySelector('.ace-ppl-cue[data-s]'))), 'cues cleared after the drop');
  // an older render still in flight must not bounce the figure back
  await render(page, base, 1); d = await dbg(page); f1 = d.figs.find(f => f.id === 1);
  ok(f1.at === 'S:office_5:0' && !f1.moving, 'a stale payload right after the drop does not bounce the figure');
  // server answer: accepted, but in slot 1
  const acc = base.map(p => p.id === 1 ? P(1, 'office_5', 1) : p);
  await render(page, acc, 1); d = await settle(page); f1 = d.figs.find(f => f.id === 1);
  ok(f1.at === 'S:office_5:1' && !f1.pending, 'follows the server slot when it differs', f1.at);
  // 2. drop on a full room
  await page.evaluate(() => { H.events.length = 0; });
  from = await figClient(page, 1); to = await roomClient(page, 'meeting_room_1', 0.3, 0.3);
  await dragTo(page, from, to);
  ok(await page.evaluate(() => document.querySelector('.ace-ppl-cue[data-cue="meeting_room_1"]').classList.contains('is-over')), 'full room highlighted while over it');
  await page.mouse.up();
  const fl = await page.evaluate(() => document.querySelector('.ace-ppl-cue[data-cue="meeting_room_1"]').classList.contains('is-flash'));
  ok(fl, 'rose flash on the full room');
  await sleep(page, 380);
  ok(await page.evaluate(() => document.querySelector('.ace-ppl-fig[data-id="1"]').classList.contains('is-shake')), 'figure shakes after snapping back');
  await sleep(page, 700); d = await dbg(page); f1 = d.figs.find(f => f.id === 1);
  const back = await figClient(page, 1);
  ok(Math.hypot(back.x - from.x, back.y - from.y) < 1.5 && f1.at === 'S:office_5:1', 'snapped back to where the server says', [from, back]);
  ok((await page.evaluate(() => H.events.length)) === 0, 'no event for a full room');
  ok(!(await page.evaluate(() => !!document.querySelector('.is-flash, .is-shake'))), 'cue classes cleaned up');
  // 3. drop outside any room (in the hallway) and outside the plan
  for (const pt of [await page.evaluate(() => { const b = document.querySelector('.ace-hall').getBoundingClientRect(); return { x: b.left + 200, y: b.top + 8 }; }), { x: 1500, y: 700 }]) {
    from = await figClient(page, 1); await dragTo(page, from, pt); await page.mouse.up(); await sleep(page, 900);
    const b2 = await figClient(page, 1); ok(Math.hypot(b2.x - from.x, b2.y - from.y) < 1.5, 'outside drop snaps back');
  }
  ok((await page.evaluate(() => H.events.length)) === 0, 'no event for outside drops');
  // 4. drop on own room: nothing sent
  from = await figClient(page, 1); to = await roomClient(page, 'office_5', 0.2, 0.5); await dragTo(page, from, to); await page.mouse.up(); await sleep(page, 600);
  ok((await page.evaluate(() => H.events.length)) === 0, 'putting a figure down in its own room sends nothing');
  // 5. a walker dropped on its own destination uses its reserved slot
  from = await figClient(page, 6); to = await roomClient(page, 'office_2', 0.4, 0.5); await dragTo(page, from, to); await page.mouse.up(); await sleep(page, 400);
  ev = await page.evaluate(() => H.events.slice()); d = await dbg(page);
  ok(ev.length === 1 && ev[0].value.id === 6 && ev[0].value.to === 'office_2' && ev[0].value.seq === 2, 'walker dropped on its destination: one event, seq 2', ev);
  ok(d.figs.find(f => f.id === 6).at === 'S:office_2:1', 'and takes its reserved slot');
  // 6. server rejects: figure walks back to where the server says
  await page.evaluate(() => { H.events.length = 0; });
  let cur2 = acc.map(p => p.id === 6 ? P(6, 'office_2', 1) : p); await render(page, cur2, 2); await settle(page);
  from = await figClient(page, 5); to = await roomClient(page, 'office_6', 0.5, 0.5); await dragTo(page, from, to); await page.mouse.up(); await sleep(page, 350);
  await render(page, cur2, 3); await render(page, cur2, 4);   // two payloads that still say office_2
  d = await dbg(page); const f5 = d.figs.find(f => f.id === 5);
  ok(f5.moving && f5.target === 'S:office_2:0', 'a rejected drop walks back to the server position', f5);
  await settle(page, 20000);
  // 7. tap: nothing selected, no event, no error
  await page.evaluate(() => { H.events.length = 0; H.clicks.length = 0; });
  from = await figClient(page, 2); await page.mouse.click(from.x, from.y); await sleep(page, 500);
  ok((await page.evaluate(() => H.events.length + H.clicks.length)) === 0, 'a tap on a figure selects nothing and sends nothing');
  // 8. a click on the room next to a figure still selects the room
  const rc = await roomClient(page, 'meeting_room_1', 0.2, 0.5); await page.mouse.click(rc.x, rc.y);
  ok((await page.evaluate(() => H.clicks.join())) === 'meeting_room_1', 'rooms stay clickable');
  // 9. right button does not start a drag
  from = await figClient(page, 2); await page.mouse.move(from.x, from.y); await page.mouse.down({ button: 'right' }); await page.mouse.move(from.x + 60, from.y + 40, { steps: 4 });
  ok(!(await dbg(page)).dragging, 'right button does not pick up'); await page.mouse.up({ button: 'right' });
  // 10. pointercancel mid-drag
  from = await figClient(page, 2); await dragTo(page, from, { x: from.x + 150, y: from.y + 120 });
  await page.evaluate(() => { const n = document.querySelector('.ace-ppl-fig[data-id="2"]'); n.dispatchEvent(new PointerEvent('pointercancel', { bubbles: true, pointerId: 1, pointerType: 'mouse' })); });
  await sleep(page, 700); d = await dbg(page);
  ok(!d.dragging && !(await page.evaluate(() => document.body.classList.contains('ace-ppl-dragging'))) && d.figs.find(f => f.id === 2).at === 'S:meeting_room_1:0', 'pointercancel ends the drag cleanly'); await page.mouse.up();
  const b3 = await figClient(page, 2); ok(Math.hypot(b3.x - from.x, b3.y - from.y) < 1.5, 'and the figure is back in place');
  // 11. release outside the window
  await page.evaluate(() => { H.events.length = 0; });
  from = await figClient(page, 2); await dragTo(page, from, { x: 800, y: 400 }); await page.mouse.move(2400, -200, { steps: 4 }); await page.mouse.up(); await sleep(page, 800); d = await dbg(page);
  ok(!d.dragging && d.figs.find(f => f.id === 2).at === 'S:meeting_room_1:0' && (await page.evaluate(() => H.events.length)) === 0, 'release outside the window snaps back, no event');
  ok(errors.length === 0, 'no console errors', errors);
  await ctx.close();
}

async function tMidDrag(browser) {
  cur = 'render arriving mid-drag';
  const { ctx, page, errors } = await open({ browser });
  const base = [P(1, 'office_1', 0), P(2, 'office_2', 0), P(3, 'meeting_room_4', 0), P(4, 'loft', 0)];
  await render(page, base, 1); await sleep(page, 300);
  let from = await figClient(page, 1); const hold = await roomClient(page, 'meeting_room_5', 0.5, 0.5);
  await dragTo(page, from, hold);
  // state swap while held: the sim moves the held person and somebody else, one more is added
  await render(page, [W(1, 'office_6', 0, 2), W(2, 'office_5', 0, 2), P(3, 'meeting_room_4', 0), P(4, 'loft', 0), W(5, 'office_3', 0, 3)], 2);
  await sleep(page, 700);
  let d = await dbg(page); const h = await figClient(page, 1);
  ok(d.dragging && Math.abs(h.x - hold.x) < 14 && Math.abs(h.y - hold.y) < 30, 'held figure stays under the pointer through a render');
  ok(d.figs.find(f => f.id === 2).st === 'walk' && d.figs.find(f => f.id === 5), 'everyone else follows the new payload');
  ok(d.figs.find(f => f.id === 1).target === 'S:office_6:0', 'held person tracks the server target logically');
  await page.evaluate(() => { H.events.length = 0; });
  await page.mouse.up(); await sleep(page, 300);
  let ev = await page.evaluate(() => H.events.slice()); d = await dbg(page);
  ok(ev.length === 1 && ev[0].value.id === 1 && ev[0].value.to === 'meeting_room_5', 'the drop still wins: one event to the drop room', ev);
  ok(d.figs.find(f => f.id === 1).at === 'S:meeting_room_5:0', 'placed in the drop room');
  await render(page, [P(1, 'meeting_room_5', 0), W(2, 'office_5', 0, 1), P(3, 'meeting_room_4', 0), P(4, 'loft', 0), W(5, 'office_3', 0, 2)], 3); await settle(page, 20000);
  // capacity changes while held: target room fills up
  from = await figClient(page, 4); const tgt = await roomClient(page, 'office_5', 0.5, 0.5); await dragTo(page, from, tgt);
  ok(await page.evaluate(() => document.querySelector('.ace-ppl-cue[data-cue="office_5"]').getAttribute('data-s') === 'ok'), 'office_5 valid before the swap');
  await render(page, [P(1, 'office_5', 1), P(2, 'office_5', 0), P(3, 'meeting_room_4', 0), P(4, 'loft', 0), P(5, 'office_3', 0)], 4);
  ok(await page.evaluate(() => document.querySelector('.ace-ppl-cue[data-cue="office_5"]').getAttribute('data-s') === 'full'), 'cue turns invalid when the room fills mid-drag');
  await page.evaluate(() => { H.events.length = 0; }); await page.mouse.up(); await sleep(page, 900);
  ok((await page.evaluate(() => H.events.length)) === 0 && (await dbg(page)).figs.find(f => f.id === 4).at === 'S:loft:0', 'drop refused with the latest capacity');
  await settle(page, 20000);
  // held person removed
  from = await figClient(page, 4); await dragTo(page, from, await roomClient(page, 'office_4', 0.5, 0.3));
  await render(page, [P(1, 'office_5', 1), P(2, 'office_5', 0), P(3, 'meeting_room_4', 0), P(5, 'office_3', 0)], 5);
  d = await dbg(page);
  ok(!d.dragging && !(await page.evaluate(() => document.body.classList.contains('ace-ppl-dragging') || !!document.querySelector('.ace-ppl-cue[data-s]'))), 'drag cancelled when the held person is removed');
  ok(d.figs.find(f => f.id === 4).removed, 'the removed person leaves');
  await page.mouse.up(); await sleep(page, 200);
  ok((await page.evaluate(() => H.events.length)) === 0, 'no event after the cancelled drag');
  await settle(page, 20000); await sleep(page, 400);
  ok((await dbg(page)).figs.length === 4, 'and is gone');
  // plan unmounts mid-drag
  from = await figClient(page, 3); await dragTo(page, from, await roomClient(page, 'office_6', 0.5, 0.5));
  await page.evaluate(() => H.unmount()); await page.mouse.up(); await sleep(page, 200);
  const after = await page.evaluate(() => ({ inst: typeof window.__acePeople, nodes: document.querySelectorAll('[class*="ace-ppl"]').length, body: document.body.className, live: window.__acePeopleMem.live }));
  ok(after.inst === 'undefined' && after.nodes === 0 && !/ace-ppl/.test(after.body) && after.live.listeners === 0, 'unmount mid-drag leaves nothing', after);
  ok(errors.length === 0, 'no console errors', errors);
  await ctx.close();
}

async function tResize(browser) {
  cur = 'resize and zoom';
  const { ctx, page, errors } = await open({ browser });
  await render(page, [P(1, 'office_1', 0), P(2, 'meeting_room_3', 1), P(3, 'office_3', 0)], 1); await settle(page);
  await render(page, [W(1, 'office_6', 0, 3), W(2, 'office_3', 1, 3), P(3, 'office_3', 0)], 2); await sleep(page, 500);
  // every sample must sit on the figure's route as laid out at that moment, inside no foreign room
  const probe = () => page.evaluate(() => { const d = __acePeople.debug(); const out = []; d.figs.forEach(f => { if (!f.route) return; let best = 1e9; for (let i = 0; i < f.route.length - 1; i++) { const pt = (k) => { if (k[0] !== '~') return d.nodes[k]; return null; }; const a = pt(f.route[i]), b = pt(f.route[i + 1]); if (!a || !b) continue; const vx = b.x - a.x, vy = b.y - a.y, L2 = vx * vx + vy * vy || 1; const t = Math.max(0, Math.min(1, ((f.x - a.x) * vx + (f.y - a.y) * vy) / L2)); best = Math.min(best, Math.hypot(f.x - a.x - vx * t, f.y - a.y - vy * t)); } const node = document.querySelector('.ace-ppl-fig[data-id="' + f.id + '"]'); const rr = document.querySelector('.ace-ppl-root').getBoundingClientRect(); const nb = node.getBoundingClientRect(); out.push({ id: f.id, off: best, w: d.rooms.office_1.x2 - d.rooms.office_1.x1, fx: f.x / rr.width, fy: f.y / rr.height, dom: Math.abs((nb.left + nb.width / 2 - rr.left) - f.x) }); }); return out; });
  let maxOff = 0, maxDom = 0, jumps = 0, n = 0; let prev = null;
  for (let i = 0; i < 30; i++) {   // drag the plan width from 71.5% down to 45% and back, in small steps, during the walk
    const w = i < 15 ? 71.5 - i * 1.8 : 46.3 + (i - 15) * 1.8;
    await page.evaluate((w) => H.setW(w), w); await sleep(page, 50);
    const pr = await probe(); pr.forEach(s => { maxOff = Math.max(maxOff, s.off); maxDom = Math.max(maxDom, s.dom); n++; });
    if (prev) pr.forEach(s => { const p = prev.find(x => x.id === s.id); if (p && (Math.abs(s.fx - p.fx) > 0.06 || Math.abs(s.fy - p.fy) > 0.06)) jumps++; });
    prev = pr;
  }
  info('width drag mid-walk: ' + n + ' samples, max distance from the live route ' + maxOff.toFixed(2) + ' px, max DOM lag ' + maxDom.toFixed(2) + ' px');
  ok(n > 20 && maxOff < 1.5, 'walk stays on the re-laid-out route while --bp-w changes', maxOff); ok(jumps === 0, 'no jump in plan-relative position (jumps ' + jumps + ')'); ok(maxDom < 2.5, 'DOM position matches the model');
  prev = null; jumps = 0; maxOff = 0;
  for (const z of [0.7, 0.85, 1.0, 1.15, 1.3, 1.0]) { await page.evaluate((z) => H.setZoom(z), z); await sleep(page, 90); const pr = await probe(); pr.forEach(s => { maxOff = Math.max(maxOff, s.off); }); if (prev) pr.forEach(s => { const p = prev.find(x => x.id === s.id); if (p && (Math.abs(s.fx - p.fx) > 0.08 || Math.abs(s.fy - p.fy) > 0.12)) jumps++; }); prev = pr; }
  ok(maxOff < 1.5 && jumps === 0, 'walk stays on the route through zoom 70..130 (max off ' + maxOff.toFixed(2) + ', jumps ' + jumps + ')');
  const d = await settle(page, 25000);
  ok(d.figs.find(f => f.id === 1).at === 'S:office_6:0' && d.figs.find(f => f.id === 2).at === 'S:office_3:1', 'both arrive');
  // settled figures follow the live rectangles: window resize, real handle drag, zoom buttons
  const rel = () => page.evaluate(() => { const d = __acePeople.debug(); return d.figs.map(f => { const r = d.rooms[f.room]; const n = document.querySelector('.ace-ppl-fig[data-id="' + f.id + '"] svg').getBoundingClientRect(); const b = document.querySelector('.st-key-clk_room_' + f.room).getBoundingClientRect(); return { id: f.id, inside: n.left >= b.left && n.right <= b.right && n.top >= b.top && n.bottom <= b.bottom + 1 }; }); });
  await page.setViewportSize({ width: 1280, height: 900 }); await sleep(page, 250); ok((await rel()).every(r => r.inside), 'inside their rooms after a window resize');
  await page.setViewportSize({ width: 1600, height: 1000 }); await sleep(page, 250);
  const hb = await page.locator('.ace-bp-handle').boundingBox();
  await page.mouse.move(hb.x + hb.width / 2, hb.y + hb.height / 2); await page.mouse.down(); await page.mouse.move(hb.x - 250, hb.y + 100, { steps: 10 });
  const during = await page.evaluate(() => ({ cls: document.body.classList.contains('ace-bp-dragging'), mine: document.body.classList.contains('ace-ppl-dragging'), w: getComputedStyle(document.documentElement).getPropertyValue('--bp-w') }));
  ok(during.cls && !during.mine && parseFloat(during.w) < 60, 'the plan resize handle still works (--bp-w ' + during.w.trim() + ')'); { const rr = await rel(); ok(rr.every(r => r.inside), 'figures inside their rooms during the handle drag', [rr, (await dbg(page)).fh, during.w]); }
  await page.mouse.up(); await sleep(page, 200); ok((await rel()).every(r => r.inside) && !(await dbg(page)).dragging, 'and after it');
  await page.locator('[data-bp-act="zoom-in"]').click(); await page.locator('[data-bp-act="zoom-in"]').click(); await sleep(page, 200);
  ok((await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--bp-z').trim())) === '1.200' && (await rel()).every(r => r.inside), 'zoom buttons work, figures follow');
  await page.locator('[data-bp-act="reset"]').click(); await sleep(page, 200);
  const idle = await dbg(page); ok(!idle.running, 'frame loop stops when nothing moves');
  ok(errors.length === 0, 'no console errors', errors);
  await ctx.close();
}

async function overlapScan(page, label) {
  return page.evaluate((label) => {
    const out = { label, figs: 0, textHits: [], figHits: [], outside: [], cramped: [], fh: __acePeople.debug().fh, hit: null };
    const d = __acePeople.debug();
    const X = (a, b) => a.left < b.right - 0.01 && a.right > b.left + 0.01 && a.top < b.bottom - 0.01 && a.bottom > b.top + 0.01;
    Object.keys(d.rooms).forEach(z => { if (d.rooms[z].cramped) out.cramped.push(z); });
    const figs = [...document.querySelectorAll('.ace-ppl-fig')].map(n => ({ id: n.getAttribute('data-id'), z: n.getAttribute('data-room'), b: n.querySelector('svg').getBoundingClientRect(), h: n.getBoundingClientRect() }));
    out.figs = figs.length; if (figs[0]) out.hit = [figs[0].h.width, figs[0].h.height];
    document.querySelectorAll('[class*="st-key-clk_room_"]').forEach(room => {
      const zid = room.className.match(/clk_room_(\w+)/)[1]; const rb = room.getBoundingClientRect(); const texts = [];
      room.querySelectorAll('.ace-room-id,.ace-room-name,.ace-room-meta > span,.ace-room-led,.ace-table,.ace-cap-label > span,.ace-cap-bar').forEach(e => { let b = e.getBoundingClientRect(); if (b.width < 1 || b.height < 1) return; if (e.matches('.ace-room-id,.ace-room-name')) { const rg = document.createRange(); rg.selectNodeContents(e); const c = rg.getBoundingClientRect(); if (c.width < 1) return; b = { left: Math.max(b.left, c.left), right: Math.min(b.right, c.right), top: b.top, bottom: b.bottom }; } const clip = e.closest('.ace-room-meta'); if (clip) { const cb = clip.getBoundingClientRect(); if (b.top >= cb.bottom - 1) return; } texts.push({ c: e.className || e.parentNode.className, b }); });
      figs.filter(f => f.z === zid).forEach(f => { texts.forEach(t => { if (X(f.b, t.b)) out.textHits.push(zid + '#' + f.id + ' x ' + t.c); }); if (f.b.left < rb.left || f.b.right > rb.right || f.b.top < rb.top || f.b.bottom > rb.bottom) out.outside.push(zid + '#' + f.id); });
    });
    for (let i = 0; i < figs.length; i++) for (let j = i + 1; j < figs.length; j++) if (X(figs[i].b, figs[j].b)) out.figHits.push(figs[i].id + 'x' + figs[j].id);
    return out;
  }, label);
}
async function tOverlap(browser) {
  cur = 'no overlap with text or each other';
  let scans = 0, figs = 0;
  for (const phone of [false, true]) for (const zoom of [0.7, 1, 1.3]) {
    const { ctx, page, errors } = await open({ browser, phone, zoom });
    for (const mode of ['demo 0/1/2/3', 'full 33']) {
      await page.evaluate((m) => { if (m[0] === 'd') H.demoFill(); else H.fullHouse(); H.replaceRoomHTML(); H.render(); }, mode);
      await settle(page, 30000); await sleep(page, 350);
      const label = (phone ? '390' : '1600') + ' z' + zoom * 100 + ' ' + mode;
      const r = await overlapScan(page, label); scans++; figs += r.figs;
      info(label + ': ' + r.figs + ' figures, height ' + r.fh + ' px, hit ' + r.hit.map(Math.round).join('x') + ', text overlaps ' + r.textHits.length + ', figure overlaps ' + r.figHits.length + ', cramped rooms ' + r.cramped.length);
      ok(r.textHits.length === 0, label + ': no figure covers room text', r.textHits.slice(0, 6)); ok(r.figHits.length === 0, label + ': no two figures overlap', r.figHits.slice(0, 6));
      ok(r.outside.length === 0, label + ': figures inside their room', r.outside.slice(0, 6)); ok(r.cramped.length === 0, label + ': no room in fallback placement', r.cramped);
      ok(r.hit[0] >= 28 && r.hit[1] >= 28, label + ': hit area at least 28x28', r.hit); ok(r.figs === (mode[0] === 'd' ? 22 : 33), label + ': every person drawn', r.figs);
    }
    ok(errors.length === 0, 'no console errors', errors);
    await ctx.close();
  }
  info(scans + ' layouts scanned, ' + figs + ' figure placements');
  // intermediate plan widths (handle range 40..100 %)
  const { ctx, page } = await open({ browser }); await page.evaluate(() => { H.fullHouse(); H.replaceRoomHTML(); H.render(); });
  const bad = [];
  await settle(page, 30000);
  for (let w = 40; w <= 100; w += 2) { await page.evaluate((w) => H.setW(w), w); await sleep(page, 220); const r = await overlapScan(page, 'w' + w); if (r.textHits.length || r.figHits.length || r.cramped.length || r.outside.length) bad.push('w' + w + '%: text ' + r.textHits.length + ' figs ' + r.figHits.length + ' cramped ' + r.cramped.join('/') + ' outside ' + r.outside.length + ' (fh ' + r.fh + ')'); }
  info('plan width sweep 40..100 %: ' + (bad.length ? bad.join(' | ') : 'clean at every width'));
  ok(bad.length === 0, 'clean at every plan width 40..100 % (zoom 100)', bad);
  await ctx.close();
}

/* The full layout sweep: plan width (--bp-w 40..100 % in 2 % steps) x window (390 phone, 768, 1024, 1440,
 * 1920 without the harness side panel, so plan widths run from ~320 to ~1600 px) x zoom 70/100/130 x
 * population 0/1/12/24/33 (12 and 24 include two hallway pausers) x both themes, plus the widest readings
 * (4-digit CO2, 2-digit headcount, MODERATE) at 33. Every standing figure is checked against the real
 * measured text boxes (dev/overlap_check.js). PPL_SWEEP=quick runs every 3rd width. */
const { SCAN } = require('./overlap_check');
const ZORDER = ['meeting_room_1', 'office_1', 'meeting_room_5', 'loft', 'office_4', 'meeting_room_3', 'office_6', 'meeting_room_2', 'office_3', 'meeting_room_6', 'office_2', 'meeting_room_4', 'office_5'];
function popSet(n) {
  const slots = []; const caps = (z) => (z.startsWith('office') ? 2 : 3);
  for (let s = 0; s < 3; s++) ZORDER.forEach(z => { if (s < caps(z)) slots.push([z, s]); });
  const pausers = n === 12 || n === 24 ? 2 : 0;
  const out = slots.slice(0, n - pausers).map(([z, s], i) => P(i + 1, z, s));
  for (let i = 0; i < pausers; i++) out.push({ id: n - pausers + i + 1, zone: 'corridor', slot: -1, to: null, to_slot: -1, eta: 0 });
  return out;
}
async function tSweep(browser) {
  cur = 'layout sweep: figures never cover text';
  const quick = process.env.PPL_SWEEP === 'quick';
  const windows = [['390', { phone: true }], ['768', { w: 768, noside: true }], ['1024', { w: 1024, noside: true }], ['1440', { w: 1440, noside: true }], ['1920', { w: 1920, noside: true }]];
  let layouts = 0, scans = 0, figsChecked = 0, pausersChecked = 0; const bad = []; const fhs = {}; let minPlan = 1e9, maxPlan = 0, minFh = 1e9;
  for (const theme of ['dark', 'light']) for (const [wname, wopts] of windows) {
    const { ctx, page, errors } = await open(Object.assign({ browser, theme }, wopts));
    for (const zoom of [0.7, 1, 1.3]) {
      await page.evaluate((z) => H.setZoom(z), zoom);
      for (let w = 40; w <= 100; w += quick ? 6 : 2) {
        await page.evaluate((w) => H.setW(w), w);
        layouts++;
        for (const [n, wide] of [[0, false], [1, false], [12, false], [24, false], [33, false], [33, true]]) {
          const people = popSet(n);
          await page.evaluate(([pp, wide]) => { H.wide = wide; H.unmount(); H.buildView(); H.people = pp; H.tick++; H.render(); }, [people, wide]);
          await page.evaluate((n) => new Promise(r => { const t0 = performance.now(); const tick = () => { const d = __acePeople && __acePeople.debug(); if ((d && d.ready && d.figs.filter(f => !f.out).length === n) || performance.now() - t0 > 1000) r(); else requestAnimationFrame(tick); }; requestAnimationFrame(() => requestAnimationFrame(tick)); }), n);
          const r = await page.evaluate(SCAN); scans++;
          const label = theme + ' ' + wname + ' z' + Math.round(zoom * 100) + ' w' + w + '% plan ' + r.planW + ' pop ' + n + (wide ? ' wide' : '');
          figsChecked += r.idle; pausersChecked += n === 12 || n === 24 ? 2 : 0;
          minPlan = Math.min(minPlan, r.planW); maxPlan = Math.max(maxPlan, r.planW);
          if (n) { minFh = Math.min(minFh, r.fh); fhs[r.fh] = (fhs[r.fh] || 0) + 1; }
          const probs = [];
          if (r.textHits.length) probs.push('text ' + r.textHits.slice(0, 3).join('; '));
          if (r.hallHits.length) probs.push('hall label ' + r.hallHits.slice(0, 2).join('; '));
          if (r.figHits.length) probs.push('figs ' + r.figHits.slice(0, 3).join(','));
          if (r.outside.length) probs.push('outside ' + r.outside.slice(0, 3).join(','));
          if (r.cramped.length) probs.push('cramped ' + r.cramped.join('/'));
          if (r.idle !== n) probs.push('drawn ' + r.idle + ' of ' + n);
          if (n && (r.minHit[0] < 27.9 || r.minHit[1] < 27.9)) probs.push('hit ' + r.minHit.map(v => v.toFixed(2)).join('x'));
          if (probs.length) bad.push(label + ': ' + probs.join(' | '));
        }
      }
    }
    ok(errors.length === 0, theme + ' ' + wname + ': no console errors', errors.slice(0, 3));
    await ctx.close();
  }
  info(layouts + ' layouts (plan ' + minPlan + '..' + maxPlan + ' px), ' + scans + ' scans, ' + figsChecked + ' standing figures checked (' + pausersChecked + ' hallway pausers); figure heights seen ' + Object.keys(fhs).sort((a, b) => a - b).join('/') + ' px');
  info('problems: ' + bad.length + (bad.length ? ' e.g. ' + bad.slice(0, 5).join(' || ') : ''));
  ok(minPlan < 340 && maxPlan > 1550, 'sweep covers plan widths ~330..1600 px', [minPlan, maxPlan]);
  ok(bad.length === 0, 'no figure covers text, the hallway label or another figure; none outside its room; no cramped room; hit area >= 28x28, in every scan', bad.slice(0, 8));
  ok(minFh >= 14, 'figures never shrink below 14 px drawing height (smallest ' + minFh + ')', minFh);
}

/* Hallway label: pausers and early walkers waiting outside a door never stand on text; walkers only
 * pass over the label, at walking pace, never stopping on it. Sampled every frame with dev/overlap_check. */
async function tHallLabel(browser) {
  cur = 'hallway label and waiting walkers';
  for (const opts of [{}, { phone: true }, { w: 1024, noside: true, theme: 'light' }]) {
    const { ctx, page, errors } = await open(Object.assign({ browser }, opts));
    const tag = opts.phone ? 'phone' : opts.w ? '1024 light' : 'harness 1600';
    const base = [P(1, 'meeting_room_1', 0), P(2, 'meeting_room_4', 0), P(3, 'meeting_room_3', 0), P(6, 'meeting_room_5', 0), P(7, 'office_3', 0)];
    const pz = (id) => ({ id, zone: 'corridor', slot: -1, to: null, to_slot: -1, eta: 0 });
    await render(page, [...base, pz(4), pz(5)], 1); await settle(page, 20000);
    // early walkers (short routes, long eta: they wait outside the door) and walkers crossing the hallway
    const walk = [W(1, 'meeting_room_2', 1, 3), W(2, 'meeting_room_6', 1, 1), W(3, 'meeting_room_4', 1, 2), W(6, 'meeting_room_4', 2, 3), W(7, 'meeting_room_6', 2, 2), pz(4), pz(5), W(8, 'meeting_room_5', 1, 3)];
    await page.evaluate((src) => { window.__SCAN = new Function('return (' + src + ')')(); }, SCAN.toString());
    await render(page, walk, 2);
    const res = await page.evaluate(() => new Promise(res => {
      const t0 = performance.now(); const over = {}; const runs = []; let idleHits = [], waited = 0, frames = 0;
      const X = (a, b) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > 0.25 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0.25;
      const loop = () => {
        frames++;
        const r = window.__SCAN(); idleHits = idleHits.concat(r.textHits, r.hallHits, r.figHits);
        const d = __acePeople.debug(); waited += d.figs.filter(f => f.wait).length;
        const lab = []; const h = document.querySelector('.ace-hall'); const tw = document.createTreeWalker(h, NodeFilter.SHOW_TEXT); let n; while ((n = tw.nextNode())) { if (!n.nodeValue.trim()) continue; const rg = document.createRange(); rg.selectNodeContents(n); lab.push(...rg.getClientRects()); }
        const now = performance.now();
        document.querySelectorAll('.ace-ppl-fig[data-st="walk"]').forEach(f => { const b = f.querySelector('svg').getBoundingClientRect(); const id = f.getAttribute('data-id'); const on = lab.some(l => l.width > 0.5 && X(b, l)); if (on && !over[id]) over[id] = now; if (!on && over[id]) { runs.push(now - over[id]); over[id] = 0; } });
        if (now - t0 < 6600) requestAnimationFrame(loop); else { const L0 = lab.filter(l => l.width > 0.5); res({ idleHits: idleHits.slice(0, 8), nIdleHits: idleHits.length, runs, waited, frames, fh: d.fh, labW: L0.length ? Math.max(...L0.map(l => l.right)) - Math.min(...L0.map(l => l.left)) : 0 }); }
      };
      requestAnimationFrame(loop);
    }));
    const maxRun = res.runs.length ? Math.max(...res.runs) : 0;
    const vmax = Math.max(11 * res.fh, 190), bound = (res.labW + res.fh * 0.65) / vmax * 1000 * 1.1 + 200;
    info(tag + ': ' + res.frames + ' frames sampled; frames with a walker waiting outside a door: ' + res.waited + '; walker passes over the hallway label (' + Math.round(res.labW) + ' px wide): ' + res.runs.length + ', longest ' + Math.round(maxRun) + ' ms (bound ' + Math.round(bound) + ' ms at the top pace)');
    ok(res.nIdleHits === 0, tag + ': no standing figure (pausers, waiting walkers, seated) covers text or another figure in any frame', res.idleHits);
    ok(res.waited > 0, tag + ': early walkers do wait outside the door (the case is exercised)');
    ok(maxRun <= bound, tag + ': a walker crosses the label at the top pace, never stopping on it', res.runs.map(Math.round));
    ok(errors.length === 0, tag + ': no console errors', errors);
    await ctx.close();
  }
}

async function tStacking(browser) {
  cur = 'stacking with hover and tooltips';
  const { ctx, page, errors } = await open({ browser });
  await page.evaluate(() => { H.fullHouse(); H.replaceRoomHTML(); H.render(); }); await sleep(page, 600);
  const rootCS = await page.evaluate(() => { const s = getComputedStyle(document.querySelector('.ace-ppl-root')); return { z: s.zIndex, tr: s.transform, op: s.opacity, fl: s.filter, iso: s.isolation, ct: s.contain, wc: s.willChange, pe: s.pointerEvents, pos: s.position, mix: s.mixBlendMode }; });
  ok(rootCS.z === 'auto' && rootCS.tr === 'none' && rootCS.op === '1' && rootCS.fl === 'none' && rootCS.iso === 'auto' && rootCS.ct === 'none' && rootCS.wc === 'auto' && rootCS.mix === 'normal', 'overlay root creates no stacking context', rootCS); ok(rootCS.pe === 'none', 'overlay root is pointer-events: none');
  const idle = await page.evaluate(() => [...document.querySelectorAll('.ace-ppl-fig')].map(n => +getComputedStyle(n).zIndex));
  ok(idle.every(z => z > 8 && z < 30), 'idle figures sit above the room buttons (8) and below a hovered room (30)', [Math.min(...idle), Math.max(...idle)]);
  // hover meeting_room_4 on its text side: its tooltip pops up over meeting_room_1's figures
  const pt = await roomClient(page, 'meeting_room_4', 0.2, 0.6); await page.mouse.move(pt.x, pt.y); await sleep(page, 350);
  const s = await page.evaluate(() => { const zOf = (z) => [...document.querySelectorAll('.ace-ppl-fig[data-room="' + z + '"]')].map(n => +getComputedStyle(n).zIndex); const room = document.querySelector('.st-key-clk_room_meeting_room_4'); const tip = room.querySelector('.ace-tip').getBoundingClientRect(); const X = (a, b) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top; const under = [...document.querySelectorAll('.ace-ppl-fig')].filter(n => X(n.querySelector('svg').getBoundingClientRect(), tip)); const f = document.querySelector('.ace-ppl-fig[data-room="meeting_room_4"]'); return { roomZ: getComputedStyle(room).zIndex, own: zOf('meeting_room_4'), tipVisible: getComputedStyle(room.querySelector('.ace-tip')).visibility, under: under.map(n => [n.getAttribute('data-room'), +getComputedStyle(n).zIndex]), lift: getComputedStyle(f).translate, others: [...document.querySelectorAll('.ace-ppl-fig:not([data-room="meeting_room_4"])')].map(n => +getComputedStyle(n).zIndex) }; });
  ok(s.roomZ === '30' && s.tipVisible === 'visible', 'hovered room is raised to 30 and shows its tooltip');
  ok(s.own.length === 3 && s.own.every(z => z > 30), "hovered room's own figures are raised above it", s.own); ok(s.lift === '0px -3px', 'and lift with the room', s.lift);
  ok(s.others.every(z => z < 30), 'all other figures stay below 30'); ok(s.under.length > 0 && s.under.every(u => u[1] < 30), 'figures under the pop-out tooltip are below it (' + s.under.length + ' figures of ' + [...new Set(s.under.map(u => u[0]))].join(', ') + ')', s.under);
  await page.locator('.st-key-bp').screenshot({ path: __dirname + '/shots/proof_tooltip_over_neighbour_figures.png' });
  // pixel proof: the tooltip paints over a neighbour's figure, the hovered room's own figures paint over the room
  const px = await page.evaluate(() => { const tip = document.querySelector('.st-key-clk_room_meeting_room_4 .ace-tip').getBoundingClientRect(); const n = [...document.querySelectorAll('.ace-ppl-fig[data-room="meeting_room_1"]')].map(x => x.querySelector('svg').getBoundingClientRect()).find(b => b.left > tip.left + 4 && b.right < tip.right - 4); const o = document.querySelector('.ace-ppl-fig[data-room="meeting_room_4"] svg').getBoundingClientRect(); return { cov: n ? { x: n.left + n.width / 2, y: n.top + n.height * 0.55 } : null, own: { x: o.left + o.width / 2, y: o.top + o.height * 0.55 }, tipBg: getComputedStyle(document.querySelector('.st-key-clk_room_meeting_room_4 .ace-tip')).backgroundColor }; });
  const { PNG } = (() => { try { return require('/Users/saleh/.npm/_npx/e41f203b7505f1fb/node_modules/pngjs'); } catch (e) { return {}; } })();
  if (PNG && px.cov) {
    const img = PNG.sync.read(await page.screenshot()); const at = (p) => { const i = (Math.round(p.y) * img.width + Math.round(p.x)) * 4; return [img.data[i], img.data[i + 1], img.data[i + 2]]; };
    const c1 = at(px.cov), c2 = at(px.own); const tb = px.tipBg.match(/\d+/g).map(Number);
    ok(Math.abs(c1[0] - tb[0]) + Math.abs(c1[1] - tb[1]) + Math.abs(c1[2] - tb[2]) < 40, 'pixel at a covered neighbour figure is tooltip background', [c1, tb]);
    ok(Math.max(...c2) > 110, "pixel at the hovered room's own figure is the shirt, not the room background", c2);
  } else info('pngjs not available: pixel proof skipped (' + JSON.stringify(px.cov) + ')');
  // pointer on a figure: the room keeps its hover look (mirror class) and the figure stays on top
  const fc = await figClient(page, 20); await page.mouse.move(fc.x, fc.y); await sleep(page, 300);
  const m = await page.evaluate(([x, y]) => { const e = document.elementFromPoint(x, y); const f = e.closest('.ace-ppl-fig'); const zone = f && f.getAttribute('data-room'); const room = zone && document.querySelector('.st-key-clk_room_' + zone); return { fig: !!f, zone, hot: room && room.classList.contains('ace-ppl-hot'), roomZ: room && getComputedStyle(room).zIndex, tip: room && getComputedStyle(room.querySelector('.ace-tip')).visibility, figZ: f && +getComputedStyle(f).zIndex, tr: room && getComputedStyle(room.querySelector('.ace-room')).transform }; }, [fc.x, fc.y]);
  ok(m.fig && m.hot && m.roomZ === '30' && m.tip === 'visible' && m.figZ > 30, 'pointer on a figure: figure on top, room keeps hover look and tooltip', m);
  await page.locator('.st-key-bp').screenshot({ path: __dirname + '/shots/proof_own_room_hover.png' });
  await page.mouse.move(5, 5); await sleep(page, 250);
  ok((await page.evaluate(() => document.querySelectorAll('.ace-ppl-hot').length)) === 0, 'mirror class removed when the pointer leaves');
  // measuring while a room is hovered must not shift its slots (hover lift is a transform)
  const before = (await dbg(page)).rooms.meeting_room_4.slots; await page.mouse.move(pt.x, pt.y); await sleep(page, 300); await page.evaluate(() => { window.dispatchEvent(new Event('resize')); }); await sleep(page, 200);
  const afterS = (await dbg(page)).rooms.meeting_room_4.slots; ok(JSON.stringify(before) === JSON.stringify(afterS), 'slots do not move when re-measured during hover');
  ok(errors.length === 0, 'no console errors', errors);
  await ctx.close();
}

async function tRemount(browser) {
  cur = 'remount and destroy';
  const { ctx, page, errors } = await open({ browser });
  const ppl = [P(1, 'office_1', 0), P(2, 'loft', 1), P(3, 'meeting_room_2', 2), W(4, 'office_4', 0, 2), { id: 5, zone: 'corridor', slot: -1, to: null, to_slot: -1, eta: 0 }];
  await render(page, ppl, 1); await settle(page, 20000);
  const cid = (await dbg(page)).cid;
  await page.evaluate(() => H.unmount());
  let s = await page.evaluate(() => ({ inst: typeof window.__acePeople, nodes: document.querySelectorAll('[class*="ace-ppl"]').length, live: Object.assign({}, window.__acePeopleMem.live), body: document.body.className }));
  ok(s.inst === 'undefined', 'window.__acePeople deleted on unmount'); ok(s.nodes === 0, 'no nodes or classes left', s.nodes);
  ok(s.live.listeners === 0 && s.live.observers === 0 && s.live.raf === 0 && s.live.nodes === 0 && s.live.instances === 0, 'live counters all zero', s.live);
  const rafQuiet = await page.evaluate(() => new Promise(res => { let calls = 0; const orig = window.requestAnimationFrame; window.requestAnimationFrame = function (f) { calls++; return orig.call(window, f); }; setTimeout(() => { window.requestAnimationFrame = orig; res(calls); }, 500); }));
  ok(rafQuiet === 0, 'no rAF loop running after destroy', rafQuiet);
  // remount: same people plus one genuinely new id
  await page.evaluate(() => H.buildView());
  await render(page, [...ppl, W(6, 'office_6', 0, 3)], 2);
  let d = await dbg(page);
  const by = (id) => d.figs.find(f => f.id === id);
  ok([1, 2, 3].every(id => !by(id).moving && by(id).at.startsWith('S:')), 'known people appear settled, no walk-in');
  ok(by(5).at.startsWith('p:') && !by(5).moving, 'the hallway pauser appears in the hallway');
  ok(by(4).moving && by(4).route[0] !== 'X', 'a known walker appears on its route, not at the entrance', by(4).route);
  ok(by(6).route && by(6).route[0] === 'X', 'only the genuinely new id walks in from the entrance');
  ok(d.cid === cid, 'cid survives the remount (made once per page load)');
  await sleep(page, 500); ok((await page.evaluate(() => [...document.querySelectorAll('.ace-ppl-fig')].filter(n => n.getAttribute('data-id') !== '6').every(n => getComputedStyle(n).opacity === '1'))), 'remounted figures are visible');
  // seq keeps increasing across remounts
  await settle(page, 20000); await page.evaluate(() => { H.events.length = 0; });
  let from = await figClient(page, 1); await dragTo(page, from, await roomClient(page, 'office_5', 0.5, 0.5)); await page.mouse.up(); await sleep(page, 200);
  const seq1 = await page.evaluate(() => H.events[0].value.seq);
  await page.evaluate(() => { H.unmount(); H.buildView(); }); await render(page, [P(1, 'office_5', 0), P(2, 'loft', 1)], 3); await sleep(page, 400);
  from = await figClient(page, 2); await dragTo(page, from, await roomClient(page, 'office_6', 0.5, 0.5)); await page.mouse.up(); await sleep(page, 200);
  const e2 = await page.evaluate(() => H.events[H.events.length - 1].value);
  ok(e2.seq === seq1 + 1 && e2.cid === cid, 'seq continues and cid is stable across a remount', [seq1, e2]);
  // enabled:false destroys
  await page.evaluate(() => H.render(H.payload([], 9, { enabled: false })));
  s = await page.evaluate(() => ({ inst: typeof window.__acePeople, nodes: document.querySelectorAll('[class*="ace-ppl"]').length, live: Object.assign({}, window.__acePeopleMem.live) }));
  ok(s.inst === 'undefined' && s.nodes === 0 && s.live.listeners === 0 && s.live.observers === 0 && s.live.instances === 0, 'enabled:false destroys everything', s);
  // the plan node is replaced without an unmount (Streamlit rebuilt the container)
  await render(page, [P(1, 'office_5', 0), P(2, 'office_6', 0), W(3, 'office_1', 0, 3)], 10); await sleep(page, 500);
  await page.evaluate(() => { window.KEEP = document.querySelector('.ace-ppl-fig[data-id="1"]'); const par = H.parent; H.buildView(); });
  await sleep(page, 300); await render(page, [P(1, 'office_5', 0), P(2, 'office_6', 0), W(3, 'office_1', 0, 2)], 11); await sleep(page, 300);
  const rp = await page.evaluate(() => ({ same: window.KEEP === document.querySelector('.ace-ppl-fig[data-id="1"]'), inPlan: !!document.querySelector('.st-key-bp_plan > .ace-ppl-root'), roots: document.querySelectorAll('.ace-ppl-root').length, n: document.querySelectorAll('.ace-ppl-fig').length }));
  ok(rp.same && rp.inPlan && rp.roots === 1 && rp.n === 3, 'a replaced plan node is re-adopted with the same figure nodes', rp);
  // mounted before the plan exists
  await page.evaluate(() => { H.unmount(); H.parent = document.createElement('div'); document.body.appendChild(H.parent); });
  await render(page, [P(1, 'office_5', 0)], 12); await page.evaluate(() => { const p = H.parent; H.buildView(); H.parent = p; }); await sleep(page, 400);
  ok((await page.evaluate(() => document.querySelectorAll('.st-key-bp_plan .ace-ppl-fig').length)) === 1, 'attaches when the plan appears after the component');
  await page.evaluate(() => { H.cleanup(); });
  ok((await page.evaluate(() => typeof window.__acePeople)) === 'undefined', 'cleanup destroys');
  ok(errors.length === 0, 'no console errors', errors);
  await ctx.close();
}

async function tReduced(browser) {
  cur = 'reduced motion';
  const { ctx, page, errors } = await open({ browser, reduced: true });
  await render(page, [P(1, 'office_1', 0), P(2, 'meeting_room_1', 0)], 1); await sleep(page, 500);
  const an = await page.evaluate(() => document.querySelector('.ace-ppl-root').getAnimations({ subtree: true }).filter(a => a.constructor.name === 'CSSAnimation').length);
  ok(an === 0, 'no idle sway or blink animations', an);
  await sampler(page);
  await render(page, [W(1, 'office_6', 0, 3), P(2, 'meeting_room_1', 0), W(3, 'loft', 0, 2)], 2);
  // On the way (in the corridor, counted in no room) the person is not drawn; they fade in at the
  // destination when the engine counts them there: eta x step_ms after the departure.
  await sleep(page, 1500);
  const mid = await dbg(page);
  ok(mid.figs.find(f => f.id === 1).out && mid.figs.find(f => f.id === 3).out, 'not drawn while on the way (eta not yet elapsed)');
  await sleep(page, 4800);
  const rows = await stopSampler(page); const d = await dbg(page);
  const s1 = rows.map(r => r.f.find(f => f.id === 1)).filter(Boolean);
  const distinct = [...new Set(s1.map(s => Math.round(s.x) + ',' + Math.round(s.y)))];
  ok(distinct.length === 2, 'the figure is only ever at the old place or the new place (positions seen: ' + distinct.length + ')', distinct);
  ok(s1.every(s => s.st !== 'walk'), 'never in the walking state'); ok(s1.some(s => s.out), 'fades out before the jump');
  ok(d.figs.find(f => f.id === 1).at === 'S:office_6:0' && !d.figs.find(f => f.id === 1).out, 'fades in at the new place');
  ok(d.figs.find(f => f.id === 3).at === 'S:loft:0', 'a new person appears at the destination, no walk-in');
  await render(page, [P(2, 'meeting_room_1', 0)], 3); await sleep(page, 700);
  ok((await dbg(page)).figs.length === 1, 'removed people fade out in place');
  await page.evaluate(() => { H.events.length = 0; });
  const from = await figClient(page, 2); await dragTo(page, from, await roomClient(page, 'office_2', 0.5, 0.5)); await page.mouse.up(); await sleep(page, 100);
  const dd = await dbg(page); const f2 = dd.figs.find(f => f.id === 2);
  ok((await page.evaluate(() => H.events.length)) === 1 && f2.at === 'S:office_2:0' && Math.abs(f2.x - dd.rooms.office_2.slots[0].x) < 1, 'drag and drop still works, placed without a glide');
  ok(errors.length === 0, 'no console errors', errors);
  await ctx.close();
}

async function tTouch(browser) {
  cur = 'touch';
  const { ctx, page, errors } = await open({ browser, phone: true, touch: true });
  await render(page, [P(1, 'office_1', 0), P(2, 'office_5', 0), P(3, 'office_5', 1)], 1); await sleep(page, 400);
  const ta = await page.evaluate(() => getComputedStyle(document.querySelector('.ace-ppl-fig')).touchAction); ok(ta === 'none', 'touch-action: none on figures');
  const tb = await page.evaluate(() => getComputedStyle(document.querySelector('.st-key-clkbtn_room_loft button')).touchAction); ok(tb === 'auto', 'rooms keep default touch-action (' + tb + ')');
  const cdp = await ctx.newCDPSession(page);
  const touch = async (type, x, y) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: type === 'touchEnd' ? [] : [{ x, y, id: 1 }] });
  const swipe = async (a, b, n = 10) => { await touch('touchStart', a.x, a.y); for (let i = 1; i <= n; i++) { await touch('touchMove', a.x + (b.x - a.x) * i / n, a.y + (b.y - a.y) * i / n); await sleep(page, 16); } };
  await page.evaluate(() => { H.events.length = 0; H.clicks.length = 0; window.scrollTo(0, 0); });
  const from = await figClient(page, 1), to = await roomClient(page, 'loft', 0.5, 0.5);
  await swipe(from, to);
  const mid = await page.evaluate(() => ({ y: window.scrollY, drag: __acePeople.debug().dragging }));
  ok(mid.drag, 'touch picks the figure up'); ok(mid.y === 0, 'dragging a figure does not scroll the page', mid.y);
  await touch('touchEnd'); await sleep(page, 400);
  const ev = await page.evaluate(() => ({ e: H.events.slice(), c: H.clicks.slice(), y: window.scrollY }));
  ok(ev.e.length === 1 && ev.e[0].value.to === 'loft' && ev.e[0].value.id === 1, 'touch drop emits one event', ev.e); ok(ev.c.length === 0, 'no room click after a touch drag'); ok(ev.y === 0, 'page did not scroll');
  // full room by touch
  await page.evaluate(() => { H.events.length = 0; });
  const f1 = await figClient(page, 1); await swipe(f1, await roomClient(page, 'office_5', 0.2, 0.5)); await touch('touchEnd'); await sleep(page, 800);
  ok((await page.evaluate(() => H.events.length)) === 0, 'touch drop on a full room emits nothing');
  // touching the plan elsewhere scrolls normally
  const a = await roomClient(page, 'meeting_room_5', 0.3, 0.5); await swipe(a, { x: a.x, y: a.y - 160 }, 12); await touch('touchEnd'); await sleep(page, 500);
  const sc = await page.evaluate(() => ({ y: window.scrollY, c: H.clicks.length })); ok(sc.y > 40, 'a swipe on the plan itself scrolls the page (scrollY ' + Math.round(sc.y) + ')');
  // tap on a figure
  await page.evaluate(() => { window.scrollTo(0, 0); H.clicks.length = 0; H.events.length = 0; }); await sleep(page, 200);
  const t2 = await figClient(page, 2); await page.touchscreen.tap(t2.x, t2.y); await sleep(page, 400);
  ok((await page.evaluate(() => H.clicks.length + H.events.length)) === 0, 'tap on a figure selects nothing');
  ok(errors.length === 0, 'no console errors', errors);
  await ctx.close();
}

async function tPerf(browser) {
  cur = 'performance';
  const { ctx, page, errors } = await open({ browser });
  const zones = ['office_1', 'office_2', 'office_3', 'office_4', 'office_5', 'office_6', 'loft', 'meeting_room_1', 'meeting_room_2', 'meeting_room_3', 'meeting_room_4', 'meeting_room_5', 'meeting_room_6'];
  const ppl = full(); await render(page, ppl, 1); await sleep(page, 500);
  // all 33 walk at once: everybody to the room 6 places on, same slot (contract-valid: every destination slot is unique)
  const walk = ppl.map(p => W(p.id, zones[(zones.indexOf(p.zone) + 6) % 13], p.slot, 3));
  const valid = walk.filter(w => w.to_slot < (w.to.startsWith('office') ? 2 : 3));
  const fixed = walk.map(w => valid.includes(w) ? w : ppl.find(p => p.id === w.id));
  await render(page, fixed, 2);
  const r = await page.evaluate(() => new Promise(res => { const ts = []; let n = 0, walking = 0; const t0 = performance.now(); const loop = (t) => { ts.push(t); if (n++ === 30) walking = __acePeople.debug().figs.filter(f => f.st === 'walk').length; if (t - t0 < 3000) requestAnimationFrame(loop); else { const d = ts.slice(1).map((v, i) => v - ts[i]).sort((a, b) => a - b); res({ frames: d.length, fps: 1000 * d.length / (ts[ts.length - 1] - ts[0]), p50: d[d.length >> 1], p95: d[Math.floor(d.length * 0.95)], max: d[d.length - 1], walking }); } }; requestAnimationFrame(loop); }));
  info(r.walking + ' figures walking: ' + r.fps.toFixed(1) + ' fps, frame p50 ' + r.p50.toFixed(1) + ' ms, p95 ' + r.p95.toFixed(1) + ' ms, max ' + r.max.toFixed(1) + ' ms (headless Chromium)');
  ok(r.walking >= 25, 'at least 25 figures walking at once', r.walking); ok(r.fps > 55, 'about 60 fps', r.fps); ok(r.p95 < 22, 'p95 frame under 22 ms', r.p95);
  // cost of our own frame callback
  const cost = await page.evaluate(() => new Promise(res => { const orig = window.requestAnimationFrame; let tot = 0, n = 0; window.requestAnimationFrame = (f) => orig.call(window, (t) => { const a = performance.now(); f(t); tot += performance.now() - a; n++; }); setTimeout(() => { window.requestAnimationFrame = orig; res({ avg: tot / Math.max(1, n), n }); }, 1500); }));
  info('layer frame callback: ' + cost.avg.toFixed(3) + ' ms average over ' + cost.n + ' frames'); ok(cost.avg < 2, 'frame callback under 2 ms on average', cost.avg);
  await settle(page, 30000);
  ok(errors.length === 0, 'no console errors', errors);
  await ctx.close();
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  const only = process.argv[2];
  const all = { tFidelity, tReconcile, tRepeat, tWalks, tTiming, tAddRemove, tDrag, tMidDrag, tResize, tOverlap, tSweep, tHallLabel, tStacking, tRemount, tReduced, tTouch, tPerf };
  for (const [name, fn] of Object.entries(all)) {
    if (only && !name.toLowerCase().includes(only.toLowerCase())) continue;
    const t0 = Date.now(); console.log('> ' + name);
    try { await fn(browser); } catch (e) { cur = name; ok(false, 'threw: ' + e.message.split('\n')[0]); console.log(e.stack.split('\n').slice(0, 4).join('\n')); }
    console.log('  (' + ((Date.now() - t0) / 1000).toFixed(1) + ' s)');
  }
  await browser.close();
  const pass = results.filter(r => r.ok).length, fail = results.length - pass;
  console.log('\nRESULT: ' + pass + ' passed, ' + fail + ' failed, ' + results.length + ' checks');
  results.filter(r => !r.ok).forEach(r => console.log('  FAILED [' + r.t + '] ' + r.msg));
  process.exit(fail ? 1 : 0);
})();
