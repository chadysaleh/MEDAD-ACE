const { chromium } = require('/Users/saleh/.npm/_npx/e41f203b7505f1fb/node_modules/playwright');
const URL = 'http://127.0.0.1:' + (process.env.PPL_PORT || 8811) + '/dev/harness.html';
async function open(opts = {}) {
  const browser = opts.browser || await chromium.launch({ headless: true });
  const phone = !!opts.phone;
  const ctx = await browser.newContext({ viewport: phone ? { width: 390, height: 844 } : { width: opts.w || 1600, height: opts.h || 1000 }, hasTouch: !!opts.touch, deviceScaleFactor: opts.dpr || 1, reducedMotion: opts.reduced ? 'reduce' : 'no-preference' });
  const page = await ctx.newPage();
  const errors = [];
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', (e) => errors.push('PAGEERROR ' + e.message));
  const qs = [];
  if (phone) qs.push('phone=1');
  if (opts.theme) qs.push('theme=' + opts.theme);
  if (opts.noside) qs.push('noside=1');
  await page.goto(URL + (qs.length ? '?' + qs.join('&') : ''));
  await page.waitForFunction(() => window.H && window.H.ready);
  await page.evaluate(() => document.fonts.ready);
  if (opts.zoom) await page.evaluate((z) => window.H.setZoom(z), opts.zoom);
  await page.waitForTimeout(150);
  return { browser, ctx, page, errors };
}
const dbg = (page) => page.evaluate(() => (window.__acePeople ? window.__acePeople.debug() : null));
module.exports = { chromium, open, dbg, URL };
