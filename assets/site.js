(function() {
  var root = document.documentElement;
  var saved = localStorage.getItem('aw-theme');
  if (saved === 'dark' || saved === 'light') { root.setAttribute('data-theme', saved); }
  else if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) { root.setAttribute('data-theme', 'dark'); }
  var themeBtn = document.getElementById('theme-toggle');
  function syncThemeLabel() {
    var dark = root.getAttribute('data-theme') === 'dark';
    var desk = themeBtn.querySelector('.theme-label-desktop');
    var mob = themeBtn.querySelector('.theme-icon-mobile');
    if (desk) desk.textContent = dark ? 'Light' : 'Dark';
    if (mob) mob.textContent = dark ? '☀' : '☾';
  }
  syncThemeLabel();
  themeBtn.addEventListener('click', function() {
    var next = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    root.setAttribute('data-theme', next);
    localStorage.setItem('aw-theme', next);
    syncThemeLabel();
  });
  document.querySelectorAll('.lang-select').forEach(function(sel) {
    sel.addEventListener('change', function() { if (sel.value) location.href = sel.value; });
  });
  var menuBtn = document.getElementById('menu-btn');
  var sidebar = document.getElementById('sidebar');
  var backdrop = document.getElementById('sidebar-backdrop');
  function setDrawer(open) {
    if (!sidebar) return;
    sidebar.classList.toggle('open', open);
    if (backdrop) backdrop.classList.toggle('open', open);
  }
  if (menuBtn && sidebar) {
    menuBtn.addEventListener('click', function() { setDrawer(!sidebar.classList.contains('open')); });
  }
  if (backdrop) {
    backdrop.addEventListener('click', function() { setDrawer(false); });
  }
  if (sidebar) {
    sidebar.querySelectorAll('a').forEach(function(a) {
      a.addEventListener('click', function() { setDrawer(false); });
    });
  }
  document.querySelectorAll('[data-tab-group]').forEach(function(group) {
    var btns = group.querySelectorAll('.tab-btn');
    var panels = group.querySelectorAll('.tab-panel');
    btns.forEach(function(btn) {
      btn.addEventListener('click', function() {
        var target = btn.getAttribute('data-tab');
        btns.forEach(function(b) { b.classList.toggle('active', b === btn); });
        panels.forEach(function(p) { p.classList.toggle('active', p.getAttribute('data-panel') === target); });
      });
    });
  });
  document.querySelectorAll('.copy-btn').forEach(function(btn) {
    btn.addEventListener('click', function() {
      var code = btn.parentElement.querySelector('code');
      if (!code || !navigator.clipboard) return;
      navigator.clipboard.writeText(code.textContent).then(function() {
        btn.textContent = 'Copied';
        setTimeout(function() { btn.textContent = 'Copy'; }, 1200);
      });
    });
  });
  var modal = document.getElementById('search-modal-backdrop');
  var input = document.getElementById('search-input');
  var results = document.getElementById('search-results');
  var trigger = document.getElementById('search-trigger');
  var base = root.getAttribute('data-base') || '';
  var indexData = null;
  function loadIndex() {
    if (indexData) return Promise.resolve(indexData);
    return fetch(base + 'search-index.json').then(function(r) { return r.json(); }).then(function(d) { indexData = d; return d; });
  }
  function openSearch() { modal.classList.add('open'); input.focus(); loadIndex().then(renderResults); }
  function closeSearch() { modal.classList.remove('open'); }
  function renderResults() {
    if (!indexData) return;
    var q = (input.value || '').trim().toLowerCase();
    var terms = q ? q.split(/\s+/) : [];
    var hits = indexData.filter(function(item) {
      if (!terms.length) return true;
      var hay = (item.title + ' ' + item.section + ' ' + item.text).toLowerCase();
      return terms.every(function(t) { return hay.indexOf(t) !== -1; });
    }).slice(0, 20);
    results.innerHTML = '';
    if (!hits.length) {
      results.innerHTML = '<div class="search-empty">검색 결과가 없습니다. / No results found.</div>';
      return;
    }
    hits.forEach(function(item) {
      var a = document.createElement('a');
      a.className = 'search-item';
      a.href = base + item.url;
      var title = document.createElement('div');
      title.innerHTML = '<strong></strong>';
      title.firstChild.textContent = item.title;
      var meta = document.createElement('div');
      meta.className = 'search-item-meta';
      meta.textContent = item.section + ' · ' + item.lang.toUpperCase();
      var snip = document.createElement('div');
      snip.className = 'search-item-snippet';
      snip.textContent = (item.text || '').slice(0, 120);
      a.appendChild(title);
      a.appendChild(meta);
      if (q) a.appendChild(snip);
      results.appendChild(a);
    });
  }
  trigger.addEventListener('click', openSearch);
  modal.addEventListener('click', function(e) { if (e.target === modal) closeSearch(); });
  input.addEventListener('input', renderResults);
  document.addEventListener('keydown', function(e) {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openSearch(); }
    else if (e.key === '/' && !['INPUT', 'TEXTAREA', 'SELECT'].includes((document.activeElement || {}).tagName)) { e.preventDefault(); openSearch(); }
    else if (e.key === 'Escape') { closeSearch(); setDrawer(false); }
  });
})();
