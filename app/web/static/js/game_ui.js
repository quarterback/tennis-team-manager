/* ============================================================
   Interface layer (owner, 2026-12: the density pass).

   One small script, no library, loaded by the base layout on every page, the
   college game and the JHSAA alike (one sim, two sets of paths). It does five
   jobs, each of which removes a page load from a decision:

   1. HOVER CARDS: any link to a program, player or coach shows that entity's
      summary card after a short hover. Links inside a card open their own card
      (nested), so a chain can be followed without leaving the page.
   2. COMPARE TRAY: Pin on a card keeps it in a tray along the bottom of the
      window, side by side with the others, across pages.
   3. INSTANT FILTERS: a GET form in the page (filters, sorts, finders) applies
      on change and swaps the page body in place instead of reloading.
   4. THE DESK: its transfer panel loads on its own, previews each destination
      as it is typed, and sends the checked rows as one batch.
   5. SEARCH (Cmd+K / Ctrl+K): programs, coaches and players by name, in the
      JHSAA on a JHSAA page and in the college universe everywhere else.

   Every server call returns HTML or JSON the server already renders; the
   script decides only WHEN to ask. Pages work without it.
   ============================================================ */
(function () {
  if (window.__jhUI) return;
  window.__jhUI = true;

  var coarse = window.matchMedia && window.matchMedia('(pointer: coarse)').matches;
  function head() { return document.querySelector('.jh-head'); }
  function scopeG() {
    var h = head();
    return (h && h.dataset.g) || new URLSearchParams(location.search).get('g') || 'boys';
  }
  function scopeU() {
    var h = head();
    var sel = document.getElementById('fm-uni');
    return (h && h.dataset.u) || new URLSearchParams(location.search).get('u') || (sel && sel.value) || '';
  }
  function inJhsaa() { return location.pathname.indexOf('/jhsaa') === 0; }

  /* ---------------------------------------------------- 1. hover cards -- */
  var CARD_RX = [
    [/^\/jhsaa\/school\/([^/]+)(?:\/\d+)?\/?$/, function (m) { return '/jhsaa/card/school/' + m[1]; }],
    [/^\/jhsaa\/player\/([^/]+)\/([^/]+)\/?$/, function (m) { return '/jhsaa/card/player/' + m[1] + '/' + m[2]; }],
    [/^\/jhsaa\/coach\/([^/]+)\/?$/, function (m) { return '/jhsaa/card/coach/' + m[1]; }]
  ];
  // The college game's entity links. A team is a query (`/teams?school=`), so it
  // is matched on the query rather than the path.
  var COLLEGE_RX = [
    [/^\/player\/([^/]+)\/?$/, function (m) { return '/card/player/' + m[1]; }],
    [/^\/coach\/([^/]+)\/?$/, function (m) { return '/card/coach/' + m[1]; }]
  ];
  function collegeCard(url) {
    var q = new URLSearchParams(url.search);
    var u = q.get('u') || scopeU();
    if (url.pathname === '/teams' && q.get('school')) {
      return '/card/team?' + new URLSearchParams({ school: q.get('school'), u: u }).toString();
    }
    for (var i = 0; i < COLLEGE_RX.length; i++) {
      var m = url.pathname.match(COLLEGE_RX[i][0]);
      if (m) return COLLEGE_RX[i][1](m) + '?' + new URLSearchParams({ u: u }).toString();
    }
    return null;
  }
  function cardUrl(a) {
    if (!a || !a.href || a.closest('[data-nocard], .jh-head, .jh-hqnav, .jh-crumb, .fm-topbar, .fm-sidebar, .bl-pager, .pager')) return null;
    var url;
    try { url = new URL(a.href, location.href); } catch (e) { return null; }
    if (url.origin !== location.origin) return null;
    var college = collegeCard(url);
    if (college) return college;
    for (var i = 0; i < CARD_RX.length; i++) {
      var m = url.pathname.match(CARD_RX[i][0]);
      if (m) {
        var q = new URLSearchParams(url.search);
        if (!q.get('g')) q.set('g', scopeG());
        return CARD_RX[i][1](m) + '?' + q.toString();
      }
    }
    return null;
  }

  var cache = {};
  function fetchCard(url) {
    if (!cache[url]) {
      cache[url] = fetch(url, { credentials: 'same-origin' }).then(function (r) {
        if (!r.ok) throw new Error(r.status);
        return r.text();
      }).catch(function (e) { delete cache[url]; throw e; });
    }
    return cache[url];
  }

  var stack = [];          // [{el, anchor}]
  var openTimer = null, closeTimer = null;

  function place(el, anchor) {
    var r = anchor.getBoundingClientRect();
    var w = el.offsetWidth, h = el.offsetHeight;
    var x = Math.min(Math.max(8, r.left), window.innerWidth - w - 8);
    var below = r.bottom + 8 + h < window.innerHeight;
    var y = below ? r.bottom + 6 : Math.max(8, r.top - h - 6);
    el.style.left = (x + window.scrollX) + 'px';
    el.style.top = (y + window.scrollY) + 'px';
  }

  function closeFrom(i) {
    while (stack.length > i) {
      var c = stack.pop();
      c.el.remove();
      c.anchor.removeAttribute('aria-describedby');
    }
  }

  function levelOf(node) {
    for (var i = stack.length - 1; i >= 0; i--) {
      if (stack[i].el.contains(node)) return i;
    }
    return -1;
  }

  function a_label(anchor) {
    var t = (anchor.textContent || '').replace(/[<>&"]/g, '').trim();
    return t.length > 40 ? t.slice(0, 40) : t;
  }

  function openCard(anchor, url) {
    var lvl = levelOf(anchor);          // -1: the page; k: inside card k
    if (stack.length > lvl + 1 && stack[lvl + 1].anchor === anchor) return;
    closeFrom(lvl + 1);
    var el = document.createElement('div');
    el.className = 'jh-pop';
    el.id = 'jh-pop-' + (lvl + 1);
    el.setAttribute('role', 'tooltip');
    el.innerHTML = '<div class="jh-pop-wait">Loading ' + (a_label(anchor) || 'summary') + '</div>';
    document.body.appendChild(el);
    stack.push({ el: el, anchor: anchor });
    anchor.setAttribute('aria-describedby', el.id);
    place(el, anchor);
    fetchCard(url).then(function (html) {
      if (!stack.some(function (c) { return c.el === el; })) return;   // closed meanwhile
      el.innerHTML = html;
      place(el, anchor);
    }).catch(function () { el.innerHTML = '<div class="jh-pop-wait">This summary could not load. The link still opens the page.</div>'; });
  }

  function keepTo(level) {
    clearTimeout(closeTimer);
    closeTimer = setTimeout(function () { closeFrom(level + 1); }, 280);
  }

  if (!coarse) {
    document.addEventListener('mouseover', function (e) {
      var a = e.target.closest && e.target.closest('a');
      var url = a && cardUrl(a);
      var lvl = levelOf(e.target);
      if (url) {
        clearTimeout(closeTimer);
        clearTimeout(openTimer);
        openTimer = setTimeout(function () { openCard(a, url); }, 260);
        return;
      }
      clearTimeout(openTimer);
      // Over card k (not on a link): keep 0..k. Over the page: keep nothing.
      if (lvl >= 0) { clearTimeout(closeTimer); if (stack.length > lvl + 1) keepTo(lvl); }
      else if (stack.length) {
        var onAnchor = stack.some(function (c) { return c.anchor.contains(e.target); });
        if (!onAnchor) keepTo(-1);
      }
    });
    document.addEventListener('mouseout', function (e) {
      var a = e.target.closest && e.target.closest('a');
      if (a && cardUrl(a)) clearTimeout(openTimer);
    });
  }
  document.addEventListener('focusin', function (e) {
    var a = e.target.closest && e.target.closest('a');
    var url = a && cardUrl(a);
    if (url && levelOf(a) < 0 && !coarse) openCard(a, url);
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && stack.length) closeFrom(0);
  });
  window.addEventListener('scroll', function () { if (stack.length) closeFrom(0); }, { passive: true });

  /* --------------------------------------------------- 2. compare tray -- */
  var PINS = 'jh-pins';
  function pins() { try { return JSON.parse(localStorage.getItem(PINS) || '[]'); } catch (e) { return []; } }
  function savePins(p) { try { localStorage.setItem(PINS, JSON.stringify(p.slice(-4))); } catch (e) {} }

  function tray() {
    var t = document.getElementById('jh-tray');
    if (!t) {
      t = document.createElement('aside');
      t.id = 'jh-tray';
      t.className = 'jh-tray';
      t.setAttribute('aria-label', 'Compare');
      t.innerHTML = '<div class="jh-tray-bar"><button type="button" class="jh-tray-toggle" aria-expanded="true"></button>' +
                    '<button type="button" class="jh-tray-clear">Clear</button></div><div class="jh-tray-cards"></div>';
      document.body.appendChild(t);
      t.querySelector('.jh-tray-toggle').addEventListener('click', function () {
        var open = t.classList.toggle('collapsed');
        this.setAttribute('aria-expanded', open ? 'false' : 'true');
        try { localStorage.setItem('jh-tray-collapsed', open ? '1' : ''); } catch (e) {}
      });
      t.querySelector('.jh-tray-clear').addEventListener('click', function () { savePins([]); renderTray(); });
      try { if (localStorage.getItem('jh-tray-collapsed')) t.classList.add('collapsed'); } catch (e) {}
    }
    return t;
  }

  function renderTray() {
    var p = pins();
    var t = document.getElementById('jh-tray');
    if (!p.length) { if (t) t.remove(); document.body.classList.remove('jh-has-tray'); return; }
    t = tray();
    document.body.classList.add('jh-has-tray');
    t.querySelector('.jh-tray-toggle').textContent = 'Compare (' + p.length + ')';
    var box = t.querySelector('.jh-tray-cards');
    box.innerHTML = '';
    p.forEach(function (pin) {
      var slot = document.createElement('div');
      slot.className = 'jh-tray-slot';
      slot.innerHTML = '<button type="button" class="jh-tray-x" aria-label="Remove ' + pin.label.replace(/"/g, '') + '">Remove</button><div class="jh-pop-wait">Loading ' + pin.label.replace(/</g, '') + '</div>';
      box.appendChild(slot);
      slot.querySelector('.jh-tray-x').addEventListener('click', function () {
        savePins(pins().filter(function (x) { return x.url !== pin.url; }));
        renderTray();
      });
      fetchCard(pin.url).then(function (html) {
        slot.querySelector('.jh-pop-wait').outerHTML = html;
        var b = slot.querySelector('[data-pin]');
        if (b) b.remove();
      }).catch(function () { slot.querySelector('.jh-pop-wait').textContent = pin.label + ' could not load. Remove it and pin it again from its page.'; });
    });
  }

  document.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('[data-pin]');
    if (!b) return;
    var root = b.closest('[data-card-root]');
    if (!root) return;
    var p = pins().filter(function (x) { return x.url !== root.dataset.pinUrl; });
    p.push({ url: root.dataset.pinUrl, label: root.dataset.pinLabel || '' });
    savePins(p);
    renderTray();
    b.textContent = 'Pinned';
  });

  /* ------------------------------------------------- 3. instant filters -- */
  function runScripts(root) {
    root.querySelectorAll('script').forEach(function (old) {
      var s = document.createElement('script');
      for (var i = 0; i < old.attributes.length; i++) s.setAttribute(old.attributes[i].name, old.attributes[i].value);
      s.textContent = old.textContent;
      old.replaceWith(s);
    });
  }

  function swapTo(url, push) {
    var main = document.querySelector('.fm-content');
    if (!main) { location.href = url; return; }
    main.classList.add('jh-swapping');
    fetch(url, { credentials: 'same-origin' }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.text();
    }).then(function (html) {
      var doc = new DOMParser().parseFromString(html, 'text/html');
      var next = doc.querySelector('.fm-content');
      if (!next) { location.href = url; return; }     // e.g. the "Building…" interstitial
      closeFrom(0);
      main.innerHTML = next.innerHTML;
      document.title = doc.title;
      if (push) history.pushState({ jh: 1 }, '', url);
      runScripts(main);
      initPage();
      main.classList.remove('jh-swapping');
    }).catch(function () { location.href = url; });
  }

  function instantForm(f) {
    if (!f || f.closest('[data-desk-load]') || f.hasAttribute('data-noinstant') || f.target) return false;
    if ((f.getAttribute('method') || 'get').toLowerCase() !== 'get') return false;
    if (!f.closest('.fm-content')) return false;
    var action = new URL(f.getAttribute('action') || location.href, location.href);
    return action.origin === location.origin;
  }

  function formUrl(f, submitter) {
    var action = new URL(f.getAttribute('action') || location.pathname, location.href);
    var fd = new FormData(f);
    if (submitter && submitter.name) fd.append(submitter.name, submitter.value);
    var q = new URLSearchParams();
    fd.forEach(function (v, k) { if (k !== 'page') q.append(k, v); });
    return action.pathname + '?' + q.toString();
  }

  document.addEventListener('submit', function (e) {
    var f = e.target;
    if (!instantForm(f)) return;
    e.preventDefault();
    swapTo(formUrl(f, e.submitter), true);
  });
  document.addEventListener('change', function (e) {
    var el = e.target;
    if (!el.matches || !el.matches('select, input[type=checkbox], input[type=radio]')) return;
    var f = el.form;
    if (!instantForm(f) || el.hasAttribute('onchange')) return;
    swapTo(formUrl(f), true);
  });
  window.addEventListener('popstate', function (e) { if (e.state && e.state.jh) location.reload(); });

  /* ---------------------------------------------------------- 4. desk -- */
  function loadPanel(box, url) {
    fetch(url, { credentials: 'same-origin' }).then(function (r) {
      return r.text().then(function (t) { return { status: r.status, html: t }; });
    }).then(function (res) {
      box.innerHTML = res.html;
      if (res.status === 202) { setTimeout(function () { loadPanel(box, url); }, 2500); return; }
      runScripts(box);        // a panel's own tabs and form scripts
      bindDesk(box);
    }).catch(function () { box.innerHTML = '<p class="jh-desk-wait">The candidates could not load. Reload the page to try again.</p>'; });
  }

  function bindDesk(box) {
    var g = scopeG();
    var count = box.querySelector('[data-desk-count]');
    function recount() {
      var n = box.querySelectorAll('[data-desk-check]:checked').length;
      if (count) count.textContent = n + ' checked';
    }
    var f = box.querySelector('[data-desk-filter]');
    if (f) f.addEventListener('change', function () {
      var q = new URLSearchParams(new FormData(f)).toString();
      box.innerHTML = '<p class="jh-desk-wait">Loading transfer candidates.</p>';
      loadPanel(box, f.getAttribute('action') + '?' + q);
    });
    var all = box.querySelector('[data-desk-all]');
    if (all) all.addEventListener('change', function () {
      box.querySelectorAll('[data-desk-check]').forEach(function (c) { c.checked = all.checked; });
      recount();
    });
    box.querySelectorAll('[data-desk-check]').forEach(function (c) { c.addEventListener('change', recount); });
    box.querySelectorAll('[data-desk-dest]').forEach(function (inp) {
      var t = null;
      inp.addEventListener('input', function () {
        var row = inp.closest('tr');
        clearTimeout(t);
        t = setTimeout(function () {
          var v = inp.value.trim();
          var cell = row.querySelector('[data-desk-slot]');
          if (!v) { cell.innerHTML = ''; return; }
          row.querySelector('[data-desk-check]').checked = true;
          recount();
          fetch('/jhsaa/desk/slot?' + new URLSearchParams({ pid: row.dataset.pid, dest: v, g: g, u: scopeU() }),
                { credentials: 'same-origin' })
            .then(function (r) { return r.text(); })
            .then(function (h) { cell.innerHTML = h; });
        }, 250);
      });
    });
    var commit = box.querySelector('[data-desk-commit]');
    if (commit) commit.addEventListener('submit', function (e) {
      var lines = [];
      box.querySelectorAll('tr[data-pid]').forEach(function (row) {
        if (!row.querySelector('[data-desk-check]').checked) return;
        lines.push(row.dataset.pid + ', ' + row.querySelector('[data-desk-dest]').value.trim());
      });
      if (!lines.length) { e.preventDefault(); return; }
      commit.querySelector('textarea[name=batch]').value = lines.join('\n');
    });
  }

  document.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('[data-confirm]');
    if (b && !window.confirm(b.getAttribute('data-confirm'))) e.preventDefault();
  });

  /* ------------------------------------------------- 5. search palette -- */
  var pal = null, palSel = 0, palItems = [], palTimer = null;
  function openPalette() {
    if (!pal) {
      pal = document.createElement('div');
      pal.className = 'jh-palette';
      pal.innerHTML = '<div class="jh-pal-box" role="dialog" aria-label="Search the association">' +
        '<input type="search" placeholder="Program, coach or player" aria-label="Search" autocomplete="off">' +
        '<ul role="listbox"></ul><p class="jh-pal-note"></p></div>';
      document.body.appendChild(pal);
      pal.addEventListener('click', function (e) { if (e.target === pal) closePalette(); });
      var inp = pal.querySelector('input');
      inp.addEventListener('input', function () {
        clearTimeout(palTimer);
        palTimer = setTimeout(function () { searchPalette(inp.value); }, 140);
      });
      inp.addEventListener('keydown', function (e) {
        if (e.key === 'ArrowDown') { palSel = Math.min(palSel + 1, palItems.length - 1); drawPalette(); e.preventDefault(); }
        else if (e.key === 'ArrowUp') { palSel = Math.max(palSel - 1, 0); drawPalette(); e.preventDefault(); }
        else if (e.key === 'Enter' && palItems[palSel]) { location.href = palItems[palSel].url; }
        else if (e.key === 'Escape') { closePalette(); }
      });
    }
    pal.hidden = false;
    var i = pal.querySelector('input');
    i.value = '';
    palItems = []; drawPalette();
    i.focus();
  }
  function closePalette() { if (pal) pal.hidden = true; }
  function searchPalette(q) {
    if (q.trim().length < 2) { palItems = []; drawPalette(); return; }
    fetch((inJhsaa() ? '/jhsaa/palette?' : '/palette?') + new URLSearchParams({ q: q, g: scopeG(), u: scopeU() }), { credentials: 'same-origin' })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        palItems = d.items || []; palSel = 0; drawPalette();
        pal.querySelector('.jh-pal-note').textContent = d.players === false ?
          'High school players appear here once the player directory has been opened this session.' : '';
      });
  }
  function drawPalette() {
    var ul = pal.querySelector('ul');
    ul.innerHTML = '';
    palItems.forEach(function (it, i) {
      var li = document.createElement('li');
      li.setAttribute('role', 'option');
      li.setAttribute('aria-selected', i === palSel ? 'true' : 'false');
      li.innerHTML = '<a href="' + it.url + '"><span class="k">' + it.kind + '</span><span class="l"></span><span class="s"></span></a>';
      li.querySelector('.l').textContent = it.label;
      li.querySelector('.s').textContent = it.sub;
      ul.appendChild(li);
    });
  }
  document.addEventListener('keydown', function (e) {
    if ((e.metaKey || e.ctrlKey) && (e.key === 'k' || e.key === 'K')) { e.preventDefault(); openPalette(); }
  });
  document.addEventListener('click', function (e) {
    if (e.target.closest && e.target.closest('[data-palette]')) { e.preventDefault(); openPalette(); }
  });

  /* ------------------------------------------------------- page setup -- */
  function leaders() {
    // Bold the best value in each column a table marks (`data-lead="max|min"` on
    // its <th>). League leaders read at a glance instead of by scanning.
    document.querySelectorAll('table[data-leaders]').forEach(function (t) {
      var ths = t.querySelectorAll('thead th, tr:first-child th');
      ths.forEach(function (th, ci) {
        var dir = th.dataset.lead;
        if (!dir) return;
        var best = null, cells = [];
        t.querySelectorAll('tbody tr, tr').forEach(function (tr) {
          var td = tr.children[ci];
          if (!td || td.tagName !== 'TD') return;
          var v = parseFloat((td.textContent || '').replace(/[^0-9.\-]/g, ''));
          if (isNaN(v)) return;
          cells.push([td, v]);
          if (best === null || (dir === 'min' ? v < best : v > best)) best = v;
        });
        cells.forEach(function (c) { if (c[1] === best) c[0].classList.add('jh-leader'); });
      });
    });
  }

  function initPage() {
    document.querySelectorAll('[data-desk-load]').forEach(function (box) {
      if (box.dataset.loaded) return;
      box.dataset.loaded = '1';
      loadPanel(box, box.dataset.deskLoad);
    });
    leaders();
  }

  function boot() { initPage(); renderTray(); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
