/* Screenshot set. Run: node people_layer/dev/shots.js */
const { chromium, open, dbg } = require('./lib');
const out = __dirname + '/shots/';
const settle = async (page) => { for (let i = 0; i < 150; i++) { const d = await dbg(page); if (d && !d.running && d.figs.every(f => !f.moving)) break; await page.waitForTimeout(100); } await page.waitForTimeout(400); };
(async () => {
  const browser = await chromium.launch({ headless: true });
  for (const theme of ['dark', 'light']) {
    for (const z of [70, 100, 130]) {
      const { ctx, page } = await open({ browser, theme, zoom: z / 100, dpr: 2 });
      await page.evaluate(() => { H.demoFill(); H.replaceRoomHTML(); H.render(); }); await settle(page);
      await page.locator('.st-key-bp').screenshot({ path: out + `desktop_${theme}_z${z}.png` });
      await ctx.close();
    }
    const ph = await open({ browser, theme, phone: true, dpr: 2 });
    await ph.page.evaluate(() => { H.demoFill(); H.replaceRoomHTML(); H.render(); }); await settle(ph.page);
    await ph.page.locator('.st-key-bp').screenshot({ path: out + `phone390_${theme}.png` });
    await ph.ctx.close();
  }
  // mid-walk, mid-drag (valid), mid-drag (full)
  const { ctx, page } = await open({ browser, theme: 'dark', dpr: 2 });
  await page.evaluate(() => { H.demoFill(); H.replaceRoomHTML(); H.render(); }); await settle(page);
  await page.evaluate(() => { const P = H.people; const mv = (id, to, s, eta) => Object.assign(P.find(p => p.id === id), { zone: 'corridor', slot: -1, to, to_slot: s, eta }); mv(1, 'office_5', 0, 3); mv(9, 'meeting_room_4', 0, 2); mv(12, 'office_5', 1, 2); mv(20, 'office_2', 1, 3); mv(4, 'meeting_room_3', 1, 2); H.people.push({ id: 40, zone: 'corridor', slot: -1, to: 'office_4', to_slot: 1, eta: 3 }, { id: 41, zone: 'corridor', slot: -1, to: null, to_slot: -1, eta: 0 }); H.tick++; H.render(); });
  await page.waitForTimeout(1900);
  await page.locator('.st-key-bp').screenshot({ path: out + 'mid_walk.png' });
  await settle(page);
  const fig = (id) => page.evaluate((id) => { const d = __acePeople.debug(); const f = d.figs.find(x => x.id === id); const r = document.querySelector('.ace-ppl-root').getBoundingClientRect(); return { x: r.left + f.x, y: r.top + f.y - d.fh * 0.5 }; }, id);
  const room = (z, fx, fy) => page.evaluate(([z, fx, fy]) => { const b = document.querySelector('.st-key-clk_room_' + z).getBoundingClientRect(); return { x: b.left + b.width * fx, y: b.top + b.height * fy }; }, [z, fx, fy]);
  const zoneOf = (st) => page.evaluate((st) => { const c = [...document.querySelectorAll('.ace-ppl-cue[data-s="' + st + '"]')].map(n => n.getAttribute('data-cue')); return c.find(z => z.startsWith('meeting')) || c[0]; }, st);
  let a = await fig(3), b = await room('office_3', 0.5, 0.2);
  await page.mouse.move(a.x, a.y); await page.mouse.down(); await page.mouse.move(a.x + 8, a.y, { steps: 2 }); b = await room(await zoneOf('ok'), 0.45, 0.6); await page.mouse.move(b.x, b.y, { steps: 10 }); await page.waitForTimeout(300);
  await page.locator('.st-key-bp').screenshot({ path: out + 'mid_drag_valid.png' });
  b = await room(await zoneOf('full'), 0.4, 0.55); await page.mouse.move(b.x, b.y, { steps: 10 }); await page.waitForTimeout(300);
  await page.locator('.st-key-bp').screenshot({ path: out + 'mid_drag_full.png' });
  await page.mouse.up(); await page.waitForTimeout(120);
  await page.locator('.st-key-bp').screenshot({ path: out + 'drop_refused_flash.png' });
  await ctx.close(); await browser.close();
  console.log('shots done');
})();
