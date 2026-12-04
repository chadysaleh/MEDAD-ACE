/* GENERATED from app.py (_BP_JS): do not edit */
(function () {
  var VERSION = 1;
  if (window.__aceBp && window.__aceBp.v === VERSION) { window.__aceBp.sync(); return; }
  if (window.__aceBp) window.__aceBp.destroy();

  var KEY = 'ace.bp.v1', W0 = 71.5, WMIN = 40, WMAX = 100, ZMIN = 0.7, ZMAX = 1.3, ZSTEP = 0.1;
  var root = document.documentElement;
  var clamp = function (v, a, b) { return Math.min(b, Math.max(a, v)); };
  var st = { w: W0, z: 1 };
  try {
    var saved = JSON.parse(localStorage.getItem(KEY) || '{}');
    if (typeof saved.w === 'number' && isFinite(saved.w)) st.w = saved.w;
    if (typeof saved.z === 'number' && isFinite(saved.z)) st.z = saved.z;
  } catch (e) {}
  st.w = clamp(st.w, WMIN, WMAX);
  st.z = clamp(st.z, ZMIN, ZMAX);

  var raf = 0, drag = null;
  function save() { try { localStorage.setItem(KEY, JSON.stringify(st)); } catch (e) {} }
  function paint() {
    raf = 0;
    root.style.setProperty('--bp-w', st.w.toFixed(2) + '%');
    root.style.setProperty('--bp-z', st.z.toFixed(3));
  }
  function schedule() { if (!raf) raf = requestAnimationFrame(paint); }
  function setText(el, t) { if (el.textContent !== t) el.textContent = t; }

  // Re-sync the (server-rendered) controls with the stored size; cheap and idempotent.
  function sync() {
    var pct = Math.round(st.z * 100), now = Math.round(st.w);
    document.querySelectorAll('.ace-bp-zoom').forEach(function (el) { if (+el.value !== pct) el.value = pct; });
    document.querySelectorAll('.ace-bp-zoomlbl').forEach(function (el) { setText(el, pct + '%'); });
    document.querySelectorAll('.ace-bp-handle').forEach(function (el) {
      if (el.getAttribute('aria-valuenow') !== String(now)) el.setAttribute('aria-valuenow', String(now));
    });
  }
  function change(patch, persist) {
    if (patch.w !== undefined) st.w = clamp(patch.w, WMIN, WMAX);
    if (patch.z !== undefined) st.z = clamp(Math.round(patch.z * 100) / 100, ZMIN, ZMAX);
    schedule(); sync();
    if (persist) save();
  }
  function endDrag() {
    if (!drag) return;
    drag = null;
    document.body.classList.remove('ace-bp-dragging');
    save(); sync();
  }

  var on = [];
  function listen(type, fn, opts) { document.addEventListener(type, fn, opts); on.push([type, fn, opts]); }

  listen('pointerdown', function (e) {
    var h = e.target.closest && e.target.closest('.ace-bp-handle');
    if (!h || (e.button !== undefined && e.button !== 0)) return;
    var box = h.closest('.st-key-zone_layout');
    if (!box) return;
    drag = { box: box, id: e.pointerId };
    try { h.setPointerCapture(e.pointerId); } catch (err) {}
    document.body.classList.add('ace-bp-dragging');
    e.preventDefault();
  });
  listen('pointermove', function (e) {
    if (!drag || e.pointerId !== drag.id) return;
    var r = drag.box.getBoundingClientRect();
    if (r.width > 0) change({ w: (e.clientX - r.left) / r.width * 100 }, false);
  });
  listen('pointerup', function (e) { if (drag && e.pointerId === drag.id) endDrag(); });
  listen('pointercancel', function (e) { if (drag && e.pointerId === drag.id) endDrag(); });
  listen('lostpointercapture', function (e) { if (drag && e.pointerId === drag.id) endDrag(); });
  listen('keydown', function (e) {
    var h = e.target.closest && e.target.closest('.ace-bp-handle');
    if (!h) return;
    var step = e.shiftKey ? 10 : 2, w = null;
    if (e.key === 'ArrowLeft') w = st.w - step;
    else if (e.key === 'ArrowRight') w = st.w + step;
    else if (e.key === 'Home') w = WMIN;
    else if (e.key === 'End') w = WMAX;
    if (w === null) return;
    e.preventDefault();
    change({ w: w }, true);
  });
  listen('dblclick', function (e) {
    if (e.target.closest && e.target.closest('.ace-bp-handle')) change({ w: W0 }, true);
  });
  listen('input', function (e) {
    var el = e.target;
    if (el.classList && el.classList.contains('ace-bp-zoom')) change({ z: (+el.value) / 100 }, false);
  });
  listen('change', function (e) {
    if (e.target.classList && e.target.classList.contains('ace-bp-zoom')) save();
  });
  listen('click', function (e) {
    var b = e.target.closest && e.target.closest('[data-bp-act]');
    if (!b) return;
    var act = b.getAttribute('data-bp-act');
    if (act === 'zoom-in') change({ z: st.z + ZSTEP }, true);
    else if (act === 'zoom-out') change({ z: st.z - ZSTEP }, true);
    else if (act === 'reset') change({ w: W0, z: 1 }, true);
  });

  // The server re-renders the toolbar on every refresh; restore its state before the next paint.
  var mo = new MutationObserver(sync);
  mo.observe(document.body, { childList: true, subtree: true });

  paint(); sync();
  window.__aceBp = {
    v: VERSION, sync: sync,
    get: function () { return { w: st.w, z: st.z }; },
    destroy: function () {
      on.forEach(function (x) { document.removeEventListener(x[0], x[1], x[2]); });
      mo.disconnect(); if (raf) cancelAnimationFrame(raf);
      document.body.classList.remove('ace-bp-dragging');
    }
  };
})();