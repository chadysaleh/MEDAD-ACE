/* The overlap check against the REAL app (a running `streamlit run app.py`).
 * Run: node people_layer/dev/real_app_check.js <port> <theme> <window width> [widths: all|none] [shot prefix]
 * Opens the Zones view, switches the live simulation on, adds people up to 33, then scans standing
 * figures with dev/overlap_check.js at the current plan width and, with "all", at --bp-w 40..100 %.
 * Optional: PPL_HANDLE_TO=<plan px> drags .ace-bp-handle until the plan is about that wide. */
const { chromium } = require('/Users/saleh/.npm/_npx/e41f203b7505f1fb/node_modules/playwright');
const { SCAN } = require('./overlap_check');
const [port, theme, W, mode, shot] = [process.argv[2] || '8501', process.argv[3] || 'dark', +(process.argv[4] || 1440), process.argv[5] || 'none', process.argv[6] || ''];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ viewport: { width: W, height: W < 500 ? 844 : 1000 }, deviceScaleFactor: 1, hasTouch: W < 500 });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  await page.goto('http://localhost:' + port + '/?theme=' + theme);
  await page.waitForSelector('.st-key-nav label[data-baseweb="radio"]', { timeout: 60000 });
  await sleep(1200);
  await page.locator('.st-key-nav label[data-baseweb="radio"]').nth(1).click();
  await page.waitForSelector('.st-key-bp_plan', { timeout: 30000 });
  await sleep(800);
  const inView = await page.evaluate(() => { const e = document.querySelector('.st-key-sim_on label'); if (!e) return false; const r = e.getBoundingClientRect(); return r.width > 0 && r.right > 0 && r.left < innerWidth; });
  if (!inView) { await page.locator('[data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapsedControl"] button').first().click().catch(() => {}); await sleep(700); }
  await page.locator('.st-key-sim_on label[data-baseweb="checkbox"]').click();
  await sleep(1500);
  const pop = () => page.evaluate(() => { const b = document.querySelector('.ace-pop b'); return b ? +b.textContent : 0; });
  for (let guard = 0; guard < 60 && (await pop()) < 33; guard++) {
    const before = await pop();
    await page.locator('.st-key-sim_pop_plus button').click();
    for (let t = 0; t < 60 && (await pop()) === before; t++) await sleep(50);
  }
  if (!inView || (W < 1100 && process.env.PPL_KEEP_SIDEBAR !== '1')) {
    await page.locator('[data-testid="stSidebar"]').hover().catch(() => {}); await sleep(300);   // the collapse control shows on hover
    await page.locator('[data-testid="stSidebarCollapseButton"] button').first().click({ force: true, timeout: 5000 }).catch(() => {}); await sleep(900);
  }
  await sleep(9000);   // everybody walked in
  if (process.env.PPL_HANDLE_TO) {
    const target = +process.env.PPL_HANDLE_TO;
    for (let k = 0; k < 4; k++) {
      const pw = await page.evaluate(() => document.querySelector('.st-key-bp_plan').getBoundingClientRect().width);
      if (Math.abs(pw - target) < 6) break;
      const hb = await page.locator('.ace-bp-handle').boundingBox();
      await page.mouse.move(hb.x + hb.width / 2, hb.y + hb.height / 2); await page.mouse.down();
      await page.mouse.move(hb.x + hb.width / 2 + (target - pw) * 1.1, hb.y + hb.height / 2, { steps: 12 }); await page.mouse.up(); await sleep(500);
    }
  }
  const results = [];
  const scanHere = async (label) => {
    // several samples: people keep walking and pausing in the real app
    const agg = { label, planW: 0, idle: 0, fh: 0, text: [], hall: [], figs: [], outside: [], cramped: [] };
    for (let s = 0; s < 4; s++) {
      const r = await page.evaluate(SCAN);
      agg.planW = r.planW; agg.fh = r.fh; agg.idle += r.idle;
      agg.text.push(...r.textHits); agg.hall.push(...r.hallHits); agg.figs.push(...r.figHits); agg.outside.push(...r.outside); agg.cramped.push(...r.cramped);
      await sleep(600);
    }
    results.push(agg);
    console.log(JSON.stringify({ label, planW: agg.planW, fh: agg.fh, idleChecked: agg.idle, text: agg.text.length, hall: agg.hall.length, figs: agg.figs.length, outside: agg.outside.length, cramped: [...new Set(agg.cramped)], eg: agg.text.concat(agg.hall, agg.figs).slice(0, 3) }));
  };
  await scanHere(theme + ' ' + W + ' as loaded');
  if (shot) { await page.locator('.st-key-bp').screenshot({ path: shot + '.png' }); }
  if (mode === 'all') {
    for (let w = 40; w <= 100; w += 4) {
      await page.evaluate((w) => document.documentElement.style.setProperty('--bp-w', w + '%'), w);
      await sleep(400);
      await scanHere(theme + ' ' + W + ' --bp-w ' + w + '%');
    }
  }
  const tot = results.reduce((a, r) => a + r.text.length + r.hall.length + r.figs.length + r.outside.length + r.cramped.length, 0);
  console.log('TOTAL layouts ' + results.length + ', standing-figure samples ' + results.reduce((a, r) => a + r.idle, 0) + ', problems ' + tot + ', console errors ' + errors.length + (errors.length ? ' ' + errors.slice(0, 3).join(' | ') : ''));
  await browser.close();
})();
