/* Figure-over-text check, run in the page (harness or the real app) with page.evaluate(SCAN).
 * Uses the real measured boxes: every visible text node's client rects (Range.getClientRects),
 * clipped to its element and to .ace-room-meta's one visible line, plus the LED, the band badge,
 * the loft tables and capacity bar, and the hallway label. A figure is its full <svg> box, no shrink.
 * Only standing figures are checked (data-st="idle"): in a room slot or pausing in the hallway. */
function SCAN() {
  const out = { figs: 0, idle: 0, textHits: [], hallHits: [], figHits: [], outside: [], cramped: [], minHit: [1e9, 1e9], fh: 0, planW: 0 };
  const plan = document.querySelector('.st-key-bp_plan');
  if (!plan) return out;
  out.planW = Math.round(plan.getBoundingClientRect().width);
  const d = window.__acePeople ? window.__acePeople.debug() : null;
  if (d) { out.fh = d.fh; Object.keys(d.rooms || {}).forEach((z) => { if (d.rooms[z].cramped) out.cramped.push(z); }); }
  const E = 0.25;   // sub-pixel tolerance only
  const X = (a, b) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > E && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > E;
  const clip = (r, c) => ({ left: Math.max(r.left, c.left), right: Math.min(r.right, c.right), top: Math.max(r.top, c.top), bottom: Math.min(r.bottom, c.bottom) });
  const ok = (r) => r.right - r.left > 0.5 && r.bottom - r.top > 0.5;
  const texts = [];
  const textOf = (el, tag, clipTo) => {
    const tw = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = tw.nextNode())) {
      if (!n.nodeValue.trim()) continue;
      const rg = document.createRange(); rg.selectNodeContents(n);
      for (const r0 of rg.getClientRects()) { const r = clip(r0, clipTo); if (ok(r)) texts.push({ tag, r }); }
    }
  };
  plan.querySelectorAll('[class*="st-key-clk_room_"]').forEach((room) => {
    const zid = room.className.match(/clk_room_(\w+)/)[1];
    const rb = room.getBoundingClientRect();
    room.querySelectorAll('.ace-room-id,.ace-room-name,.ace-room-meta,.ace-cap-label').forEach((el) => {
      if (getComputedStyle(el).display === 'none') return;
      textOf(el, zid + ' ' + el.className.split(' ')[0], clip(el.getBoundingClientRect(), rb));
    });
    room.querySelectorAll('.ace-room-led,.ace-cap-bar,.ace-table').forEach((el) => { const r = el.getBoundingClientRect(); if (ok(r)) texts.push({ tag: zid + ' ' + el.className, r }); });
  });
  const hall = plan.querySelector('.ace-hall');
  const hallTexts = [];
  if (hall) { const n0 = texts.length; textOf(hall, 'hall label', hall.getBoundingClientRect()); hallTexts.push(...texts.slice(n0)); }
  const figs = [...plan.querySelectorAll('.ace-ppl-fig')].filter((n) => !n.classList.contains('is-out'));
  out.figs = figs.length;
  const idle = figs.filter((n) => n.getAttribute('data-st') === 'idle').map((n) => ({ id: n.getAttribute('data-id'), room: n.getAttribute('data-room') || '', b: n.querySelector('svg').getBoundingClientRect(), h: n.getBoundingClientRect() }));
  out.idle = idle.length;
  idle.forEach((f) => {
    out.minHit = [Math.min(out.minHit[0], f.h.width), Math.min(out.minHit[1], f.h.height)];
    texts.forEach((t) => { if (X(f.b, t.r)) (t.tag === 'hall label' ? out.hallHits : out.textHits).push('#' + f.id + '(' + (f.room || 'hall') + ') x ' + t.tag); });
    if (f.room) { const rb = plan.querySelector('.st-key-clk_room_' + f.room).getBoundingClientRect(); if (f.b.left < rb.left - E || f.b.right > rb.right + E || f.b.top < rb.top - E || f.b.bottom > rb.bottom + E) out.outside.push('#' + f.id + ' ' + f.room); }
  });
  for (let i = 0; i < idle.length; i++) for (let j = i + 1; j < idle.length; j++) if (X(idle[i].b, idle[j].b)) out.figHits.push(idle[i].id + '(' + (idle[i].room || 'hall') + ')x' + idle[j].id + '(' + (idle[j].room || 'hall') + ')');
  out.hallLabel = hallTexts.length;
  return out;
}
module.exports = { SCAN };
