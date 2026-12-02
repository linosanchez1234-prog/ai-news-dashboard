/* ===== AI News Dashboard — Client-side App ===== */
(function () {
  'use strict';

  // --- Constants ---
  const SCHEMA_VERSION = 2;
  const STORAGE_PREFIX = `ainews_v${SCHEMA_VERSION}_`;
  const DEFAULT_SHOW = 30;
  const STALE_HOURS = 36;
  const DATA_URL = 'data/latest.json';
  // Posts from these domains get the "Official Lab" badge and filter.
  const OFFICIAL_DOMAINS = ['openai.com', 'anthropic.com', 'deepmind.google', 'blog.google', 'ai.google', 'ai.meta.com'];

  // --- State ---
  let allArticles = [];
  let filteredArticles = [];
  let currentTab = 'all';
  let activeChips = new Set();
  let focusIndex = -1;
  let showCount = DEFAULT_SHOW;
  let schemaVersion = null;
  let lastTop = [];                       // Top 3 shown in the banner, excluded from sections
  const sectionLimits = { news: 12, research: 5 };

  // --- DOM refs ---
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => document.querySelectorAll(sel);

  const searchInput = $('#searchInput');
  const lastUpdatedEl = $('#lastUpdated');
  const staleBanner = $('#staleBanner');
  const articleList = $('#articleList');
  const loadingState = $('#loadingState');
  const emptyState = $('#emptyState');
  const emptyTitle = $('#emptyTitle');
  const emptyMessage = $('#emptyMessage');
  const clearFiltersBtn = $('#clearFiltersBtn');
  const showMoreWrap = $('#showMoreWrap');
  const showMoreBtn = $('#showMoreBtn');
  const sortSelect = $('#sortSelect');
  const unreadToggle = $('#unreadToggle');
  const markAllReadBtn = $('#markAllRead');
  const articleCountEl = $('#articleCount');
  const themeToggle = $('#themeToggle');
  const primaryTabs = $('#primaryTabs');
  const productChips = $('#productChips');
  const topicChips = $('#topicChips');
  const discoverySection = $('#discoverySection');
  const spotlightWrap = $('#spotlightWrap');
  const discoveryGrid = $('#discoveryGrid');
  const randomPickBtn = $('#randomPickBtn');
  const takeawaysEl = $('#takeaways');
  const takeawaysList = $('#takeawaysList');
  const officialToggle = $('#officialToggle');
  const refreshBtn = $('#refreshBtn');

  // --- LocalStorage Helpers ---
  function lsGet(key, fallback) {
    try {
      const v = localStorage.getItem(STORAGE_PREFIX + key);
      return v ? JSON.parse(v) : fallback;
    } catch { return fallback; }
  }
  function lsSet(key, val) {
    try { localStorage.setItem(STORAGE_PREFIX + key, JSON.stringify(val)); } catch {}
  }
  function migrateStorage(newVersion) {
    const theme = lsGet('theme', null);
    // Clear all ainews keys
    Object.keys(localStorage).forEach(k => {
      if (k.startsWith('ainews_')) localStorage.removeItem(k);
    });
    // Restore theme
    if (theme) lsSet('theme', theme);
  }

  let readSet = new Set(lsGet('read', []));
  let savedSet = new Set(lsGet('saved', []));

  function saveReadState() { lsSet('read', [...readSet]); }
  function saveSavedState() { lsSet('saved', [...savedSet]); }

  officialToggle.checked = lsGet('officialOnly', false);

  function isOfficial(article) {
    try {
      const host = new URL(article.url).hostname.toLowerCase();
      return OFFICIAL_DOMAINS.some(d => host === d || host.endsWith('.' + d));
    } catch { return false; }
  }

  // --- Theme ---
  function initTheme() {
    const saved = lsGet('theme', null);
    const theme = saved || (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
    document.body.setAttribute('data-theme', theme);
  }
  themeToggle.addEventListener('click', () => {
    const current = document.body.getAttribute('data-theme');
    const next = current === 'dark' ? 'light' : 'dark';
    document.body.setAttribute('data-theme', next);
    lsSet('theme', next);
  });

  // --- Data Loading ---
  async function loadData(force = false) {
    try {
      const res = await fetch(DATA_URL, { cache: force ? 'no-store' : 'default' });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();

      // Schema version check
      schemaVersion = data.schema_version || 1;
      if (schemaVersion !== SCHEMA_VERSION) {
        migrateStorage(schemaVersion);
        readSet = new Set();
        savedSet = new Set();
      }

      allArticles = (data.articles || []).map(a => ({ ...a, is_official: isOfficial(a) }));
      updateLastUpdated(data.last_updated);
      buildChips();
      applyFilters();
      loadingState.style.display = 'none';
    } catch (err) {
      if (allArticles.length) return; // keep showing what we have
      loadingState.innerHTML = `<p style="color:var(--trending-text)">Failed to load articles. ${escText(err.message)}</p>`;
    }
  }

  refreshBtn.addEventListener('click', async () => {
    refreshBtn.classList.add('spinning');
    refreshBtn.disabled = true;
    await loadData(true);
    refreshBtn.classList.remove('spinning');
    refreshBtn.disabled = false;
  });

  function updateLastUpdated(ts) {
    if (!ts) return;
    const d = new Date(ts);
    const now = new Date();
    const hoursAgo = (now - d) / 3600000;
    const fmt = new Intl.RelativeTimeFormat('en', { numeric: 'auto' });

    if (hoursAgo < 1) lastUpdatedEl.textContent = `Updated: just now`;
    else if (hoursAgo < 24) lastUpdatedEl.textContent = `Updated: ${Math.round(hoursAgo)}h ago`;
    else lastUpdatedEl.textContent = `Updated: ${Math.round(hoursAgo / 24)}d ago`;

    staleBanner.style.display = hoursAgo > STALE_HOURS ? 'block' : 'none';
  }

  // --- Build filter chips dynamically ---
  function buildChips() {
    const platformCounts = {};
    const topicCounts = {};

    allArticles.forEach(a => {
      (a.categories || []).forEach(c => {
        if (['Research', 'Industry', 'Open Source'].includes(c)) {
          topicCounts[c] = (topicCounts[c] || 0) + 1;
        } else if (c !== 'Discovery') {
          platformCounts[c] = (platformCounts[c] || 0) + 1;
        }
      });
    });

    productChips.innerHTML = '';
    Object.keys(platformCounts).sort().forEach(name => {
      const btn = document.createElement('button');
      btn.className = 'chip';
      btn.dataset.filter = name;
      btn.textContent = `${name} (${platformCounts[name]})`;
      btn.addEventListener('click', () => toggleChip(btn));
      productChips.appendChild(btn);
    });

    topicChips.innerHTML = '';
    ['Research', 'Industry', 'Open Source'].forEach(name => {
      if (!topicCounts[name]) return;
      const btn = document.createElement('button');
      btn.className = 'chip';
      btn.dataset.filter = name;
      btn.textContent = `${name} (${topicCounts[name]})`;
      btn.addEventListener('click', () => toggleChip(btn));
      topicChips.appendChild(btn);
    });
  }

  function toggleChip(btn) {
    const filter = btn.dataset.filter;
    if (activeChips.has(filter)) {
      activeChips.delete(filter);
      btn.classList.remove('active');
    } else {
      activeChips.add(filter);
      btn.classList.add('active');
    }
    showCount = DEFAULT_SHOW;
    applyFilters();
  }

  // --- Tabs ---
  primaryTabs.addEventListener('click', (e) => {
    const btn = e.target.closest('.tab-btn');
    if (!btn) return;
    $$('.tab-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    currentTab = btn.dataset.tab;
    activeChips.clear();
    $$('.chip').forEach(c => c.classList.remove('active'));
    showCount = DEFAULT_SHOW;

    productChips.style.display = currentTab === 'products' ? 'flex' : 'none';
    topicChips.style.display = currentTab === 'topics' ? 'flex' : 'none';

    applyFilters();
  });

  // --- Filtering & Sorting ---
  function applyFilters() {
    const query = searchInput.value.toLowerCase().trim();
    const unreadOnly = unreadToggle.checked;
    const sort = sortSelect.value;

    let articles = [...allArticles];

    // Tab filter
    if (currentTab === 'discovery') {
      articles = articles.filter(a => (a.categories || []).includes('Discovery'));
    } else if (currentTab === 'saved') {
      articles = articles.filter(a => savedSet.has(a.id));
    } else if (currentTab === 'official') {
      articles = articles.filter(a => a.is_official);
    } else if (currentTab === 'products' || currentTab === 'topics') {
      if (activeChips.size > 0) {
        articles = articles.filter(a =>
          (a.categories || []).some(c => activeChips.has(c))
        );
      }
    }

    // Search
    if (query) {
      articles = articles.filter(a =>
        (a.title || '').toLowerCase().includes(query) ||
        (a.summary || '').toLowerCase().includes(query) ||
        (a.source || '').toLowerCase().includes(query) ||
        (a.categories || []).some(c => c.toLowerCase().includes(query))
      );
    }

    // Official labs only
    if (officialToggle.checked) {
      articles = articles.filter(a => a.is_official);
    }

    // Unread only
    if (unreadOnly) {
      articles = articles.filter(a => !readSet.has(a.id));
    }

    // Sort
    if (sort === 'recent') {
      articles.sort((a, b) => new Date(b.published) - new Date(a.published));
    } else if (sort === 'authority') {
      articles.sort((a, b) => (b.authority_weight || 0) - (a.authority_weight || 0));
    } else {
      articles.sort((a, b) => (b.score || 0) - (a.score || 0));
    }

    filteredArticles = articles;
    focusIndex = -1;
    renderTakeaways(query);

    if (currentTab === 'discovery') {
      renderDiscovery(articles);
    } else {
      renderArticles(articles);
    }
  }

  // --- Top 3 Takeaways ---
  // News only (no arXiv, no newsletters), last 48h, one story per source.
  // Official lab posts get a boost so a lab launch outranks coverage of it.
  function renderTakeaways(query) {
    const show = currentTab === 'all' && !query;
    lastTop = [];
    if (!show) { takeawaysEl.style.display = 'none'; return; }

    const pick = (hours) => {
      const cutoff = Date.now() - hours * 3600000;
      return allArticles
        .filter(a => !a.is_research && !a.is_aggregator && new Date(a.published).getTime() >= cutoff)
        .filter(a => !officialToggle.checked || a.is_official)
        .map(a => ({ a, rank: (a.score || 0) + (a.is_official ? 10 : 0) + (a.also_covered_by || []).length * 3 }))
        .sort((x, y) => y.rank - x.rank);
    };
    let ranked = pick(48);
    if (ranked.length < 3) ranked = pick(24 * 7);

    const seen = new Set();
    const top = [];
    for (const { a } of ranked) {
      if (seen.has(a.source)) continue;
      seen.add(a.source);
      top.push(a);
      if (top.length === 3) break;
    }
    lastTop = top;
    if (!top.length) { takeawaysEl.style.display = 'none'; return; }

    takeawaysList.innerHTML = top.map((a, i) => `
      <li class="takeaway">
        <a class="takeaway-link" href="${escAttr(a.url)}" target="_blank" rel="noopener noreferrer">
          <span class="takeaway-num">${i + 1}</span>
          <span class="takeaway-source">${avatarHTML(a, 'sm')}<span class="takeaway-source-name">${escText(shortSource(a.source))}</span>${a.is_official ? '<span class="official-badge">Official</span>' : ''}</span>
          <span class="takeaway-title">${escText(a.title)}</span>
          ${firstSentence(a.summary, 150, a.title) ? `<span class="takeaway-blurb">${escText(firstSentence(a.summary, 150, a.title))}</span>` : ''}
          <span class="takeaway-meta">${getTimeAgo(a.published)}</span>
        </a>
      </li>`).join('');
    takeawaysEl.style.display = 'block';
  }

  // --- Render Articles ---
  // Default view: sectioned briefing instead of one long list.
  function isBriefing() {
    return currentTab === 'all' && !searchInput.value.trim() && sortSelect.value === 'discussed';
  }

  function sectionHead(title, count, extra = '') {
    return `<div class="section-head"><h2>${title}</h2><span class="section-count">${count}</span>${extra}</div>`;
  }

  function dayLabel(iso) {
    const d = new Date(iso); const now = new Date();
    const start = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
    const days = Math.round((start(now) - start(d)) / 86400000);
    if (days <= 0) return 'Today';
    if (days === 1) return 'Yesterday';
    if (days < 7) return d.toLocaleDateString(undefined, { weekday: 'long' });
    return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  }

  function renderBriefing(articles) {
    discoverySection.style.display = 'none';
    articleList.style.display = 'block';
    showMoreWrap.style.display = 'none';
    const topIds = new Set(lastTop.map(a => a.id));
    const rest = articles.filter(a => !topIds.has(a.id));
    const byRecent = (x, y) => new Date(y.published) - new Date(x.published);
    const labs = rest.filter(a => a.is_official).sort(byRecent);
    const news = rest.filter(a => !a.is_official && !a.is_research).sort(byRecent);
    const research = rest.filter(a => a.is_research).sort((x, y) => (y.score || 0) - (x.score || 0));

    if (!articles.length) { renderArticles([], true); return; }
    emptyState.style.display = 'none';
    articleCountEl.textContent = `${articles.length} stories`;

    let i = 0;
    let html = '';
    if (labs.length) {
      html += `<section class="feed-section labs-section">${sectionHead('From the labs', labs.length,
        labs.length > 5 ? '<button class="section-link" data-goto="official">See all \u2192</button>' : '')}
        ${labs.slice(0, 5).map(a => cardHTML(a, i++)).join('')}</section>`;
    }
    if (news.length) {
      let lastDay = '';
      const shown = news.slice(0, sectionLimits.news);
      html += `<section class="feed-section">${sectionHead('In the news', news.length)}`;
      shown.forEach(a => {
        const day = dayLabel(a.published);
        if (day !== lastDay) { html += `<div class="day-label">${day}</div>`; lastDay = day; }
        html += cardHTML(a, i++);
      });
      if (news.length > shown.length) html += `<button class="btn-more" data-more="news">Show ${Math.min(12, news.length - shown.length)} more</button>`;
      html += '</section>';
    }
    if (research.length) {
      const shown = research.slice(0, sectionLimits.research);
      html += `<section class="feed-section">${sectionHead('Research papers', research.length)}
        <div class="compact-list">${shown.map(a => cardHTML(a, i++)).join('')}</div>
        ${research.length > shown.length ? `<button class="btn-more" data-more="research">Show all ${research.length}</button>` : ''}
      </section>`;
    }
    articleList.innerHTML = html;
    attachCardEvents();
  }

  articleList.addEventListener('click', (e) => {
    const more = e.target.closest('[data-more]');
    if (more) {
      const key = more.dataset.more;
      sectionLimits[key] = key === 'research' ? Infinity : sectionLimits[key] + 12;
      renderBriefing(filteredArticles);
      return;
    }
    const go = e.target.closest('[data-goto]');
    if (go) {
      const tab = document.querySelector(`.tab-btn[data-tab="${go.dataset.goto}"]`);
      if (tab) { tab.click(); window.scrollTo({ top: 0, behavior: 'smooth' }); }
    }
  });

  function attachCardEvents() {
    articleList.querySelectorAll('.article-card').forEach((el, i) => {
      el.addEventListener('click', (e) => {
        if (e.target.closest('.card-actions') || e.target.closest('.btn-read')) return;
        toggleExpand(i);
      });
    });
    articleList.querySelectorAll('.btn-save').forEach(btn => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        const id = btn.dataset.id;
        if (savedSet.has(id)) { savedSet.delete(id); btn.classList.remove('saved'); btn.textContent = '\u2606'; }
        else { savedSet.add(id); btn.classList.add('saved'); btn.textContent = '\u2605'; }
        saveSavedState();
      });
    });
  }

  function renderArticles(articles, forceFlat = false) {
    if (!forceFlat && isBriefing() && articles.length) { renderBriefing(articles); return; }
    discoverySection.style.display = 'none';
    articleList.style.display = 'block';

    if (articles.length === 0) {
      articleList.innerHTML = '';
      emptyState.style.display = 'block';
      emptyTitle.textContent = searchInput.value ? 'No articles match your search' : 'No articles found';
      emptyMessage.textContent = searchInput.value ? 'Try different keywords.' : 'Check back later for fresh articles.';
      clearFiltersBtn.style.display = (activeChips.size > 0 || searchInput.value) ? 'inline-block' : 'none';
      showMoreWrap.style.display = 'none';
      articleCountEl.textContent = '';
      return;
    }

    emptyState.style.display = 'none';
    const visible = articles.slice(0, showCount);
    articleCountEl.textContent = `${visible.length} of ${articles.length}`;

    articleList.innerHTML = visible.map((a, i) => cardHTML(a, i)).join('');
    showMoreWrap.style.display = articles.length > showCount ? 'block' : 'none';

    attachCardEvents();
  }

  // --- Source identity: colored initials so sources are recognizable at a glance ---
  const SOURCE_INITIALS = {
    'OpenAI Blog': 'OA', 'Anthropic Blog': 'A', 'Google DeepMind': 'DM', 'Google AI Blog': 'G',
    'Meta AI Blog': 'M', 'TechCrunch AI': 'TC', 'The Verge AI': 'V', 'MIT Tech Review': 'MIT',
    'Wired AI': 'W', 'Ars Technica': 'Ars', 'VentureBeat AI': 'VB', 'Hugging Face Blog': 'HF',
    'Simon Willison': 'SW', 'The Rundown AI': 'R', "Ben's Bites": 'BB', 'Hacker News AI': 'HN',
  };
  // Fixed, well-separated colors for known sources; others get a hashed hue.
  const SOURCE_COLORS = {
    'OpenAI Blog': '#10a37f', 'Anthropic Blog': '#c2603d', 'Google DeepMind': '#0b7f86', 'Google AI Blog': '#1a73e8',
    'Meta AI Blog': '#0866ff', 'TechCrunch AI': '#0a8a00', 'The Verge AI': '#5b21ff', 'MIT Tech Review': '#a31f34',
    'Wired AI': '#1f1f1f', 'Ars Technica': '#e8590c', 'VentureBeat AI': '#7c2d12', 'Hugging Face Blog': '#d97706',
    'Simon Willison': '#475569', 'The Rundown AI': '#db2777', "Ben's Bites": '#9333ea', 'Hacker News AI': '#f97316',
  };
  function shortSource(name) { return (name || '').replace(/\s+(Blog|AI)$/i, '') || name; }
  function sourceHue(name) {
    let h = 0; for (const c of name || '') h = (h * 31 + c.charCodeAt(0)) % 360; return h;
  }
  function avatarHTML(a, size = '') {
    const name = a.source || '';
    const initials = SOURCE_INITIALS[name] || name.split(/\s+/).slice(0, 2).map(w => w[0]).join('').toUpperCase();
    const bg = SOURCE_COLORS[name] || `hsl(${sourceHue(name)} 50% 42%)`;
    return `<span class="avatar ${size}" style="background:${bg}" aria-hidden="true">${escText(initials)}</span>`;
  }
  function firstSentence(text, max = 200, title = '') {
    let t = (text || '').replace(/\s+/g, ' ').trim();
    if (!t || /^arXiv:/i.test(t)) return '';
    if (/^(portrait|photo|image|illustration|screenshot) of\b/i.test(t)) return ''; // image alt text
    t = t.replace(/^(release|news|update):\s*/i, '');
    const tl = (title || '').trim().toLowerCase();
    if (tl && t.toLowerCase().startsWith(tl)) t = t.slice(tl.length).replace(/^[\s:.\-\u2013\u2014]+/, '');
    if (!t) return '';
    const first = t.split(/(?<=[.!?])\s+/)[0];
    return first.length > max ? first.slice(0, max - 3).replace(/\s+\S*$/, '') + '\u2026' : first;
  }

  function cardHTML(article, index) {
    const isRead = readSet.has(article.id);
    const isSaved = savedSet.has(article.id);
    const timeAgo = getTimeAgo(article.published);
    const tier = (article.tier || '').toLowerCase();
    const showTier = !article.is_research && tier === 'trending'; // "Notable" was on nearly every card
    const covered = (article.also_covered_by || []);
    const cats = (article.categories || []).map(c => `<span class="tag">#${escText(c.toLowerCase().replace(/\s/g, '-'))}</span>`).join(' ');
    const preview = article.is_research ? '' : firstSentence(article.summary, 200, article.title);

    if (article.is_research) {
      return `
      <div class="article-card compact${isRead ? ' read' : ''}" data-index="${index}" data-id="${article.id}">
        <div class="compact-row">
          <span class="card-title">${escText(article.title)}</span>
          <span class="card-actions">
            <button class="btn-save${isSaved ? ' saved' : ''}" data-id="${article.id}" title="Save">${isSaved ? '\u2605' : '\u2606'}</button>
          </span>
        </div>
        <div class="card-meta"><span>${escText(article.source)}</span><span>\u00b7</span><span>${timeAgo}</span></div>
        <div class="card-expanded" style="display:none;">
          <p>${escText((article.summary || 'No summary available.').replace(/^arXiv:\S+\s+Announce Type:\s*\w+\s*Abstract:\s*/i, ''))}</p>
          <a class="btn-read" href="${escAttr(article.url)}" target="_blank" rel="noopener noreferrer">Read paper \u2197</a>
        </div>
      </div>`;
    }

    return `
      <div class="article-card${isRead ? ' read' : ''}${article.is_official ? ' is-official' : ''}" data-index="${index}" data-id="${article.id}">
        ${avatarHTML(article)}
        <div class="card-body">
          <div class="card-meta top">
            <span class="card-source">${escText(shortSource(article.source))}</span>
            <span>\u00b7</span><span>${timeAgo}</span>
            ${article.is_official ? '<span class="official-badge">Official Lab</span>' : ''}
            ${showTier ? '<span class="tier-badge tier-trending">Trending</span>' : ''}
          </div>
          <div class="card-title">${escText(article.title)}</div>
          ${preview ? `<div class="card-preview">${escText(preview)}</div>` : ''}
          ${covered.length ? `<div class="card-covered">Also in ${escText(covered.slice(0, 3).join(', '))}${covered.length > 3 ? ` +${covered.length - 3}` : ''}</div>` : ''}
          <div class="card-expanded" style="display:none;">
            <p>${escText(article.summary || 'No summary available.')}</p>
            ${cats ? `<div class="card-tags">${cats}</div>` : ''}
            <a class="btn-read" href="${escAttr(article.url)}" target="_blank" rel="noopener noreferrer">Read article \u2197</a>
          </div>
        </div>
        <span class="card-actions">
          <button class="btn-save${isSaved ? ' saved' : ''}" data-id="${article.id}" title="Save">${isSaved ? '\u2605' : '\u2606'}</button>
          <a class="btn-open" href="${escAttr(article.url)}" target="_blank" rel="noopener noreferrer" title="Open" aria-label="Open article">&#8599;</a>
        </span>
      </div>`;
  }

  function toggleExpand(index) {
    const cards = articleList.querySelectorAll('.article-card');
    cards.forEach((c, i) => {
      const expanded = c.querySelector('.card-expanded');
      if (i === index) {
        const isOpen = expanded.style.display !== 'none';
        expanded.style.display = isOpen ? 'none' : 'block';
        c.classList.toggle('expanded', !isOpen);
        if (!isOpen) {
          const id = c.dataset.id;
          readSet.add(id);
          saveReadState();
          c.classList.add('read');
        }
      } else {
        expanded.style.display = 'none';
        c.classList.remove('expanded');
      }
    });
    focusIndex = index;
    updateFocus();
  }

  // --- Discovery Rendering ---
  function renderDiscovery(articles) {
    articleList.style.display = 'none';
    discoverySection.style.display = 'block';
    showMoreWrap.style.display = 'none';
    emptyState.style.display = articles.length === 0 ? 'block' : 'none';

    if (articles.length === 0) {
      spotlightWrap.innerHTML = '';
      discoveryGrid.innerHTML = '';
      return;
    }

    // Spotlight: highest scored discovery article
    const spotlight = articles[0];
    const isNew = !readSet.has(spotlight.id);
    spotlightWrap.innerHTML = `
      <div class="spotlight-card article-card" data-id="${spotlight.id}">
        <div class="card-header">
          <span class="source-badge">${escText(spotlight.source)}</span>
          <span class="card-title">${escText(spotlight.title)}${isNew ? '<span class="new-badge">NEW</span>' : ''}</span>
        </div>
        <p style="margin-top:8px;font-size:0.85rem;color:var(--text-muted)">${escText(spotlight.summary || '')}</p>
        <div class="card-meta" style="margin-top:8px;">
          <span>${getTimeAgo(spotlight.published)}</span>
          <a class="btn-open" href="${escAttr(spotlight.url)}" target="_blank" rel="noopener noreferrer">Open article &#8599;</a>
        </div>
      </div>`;

    // Grid: rest
    discoveryGrid.innerHTML = articles.slice(1, 13).map(a => cardHTML(a, 0)).join('');

    articleCountEl.textContent = `${articles.length} discoveries`;
  }

  // --- Keyboard Navigation ---
  document.addEventListener('keydown', (e) => {
    if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT') return;

    const cards = articleList.querySelectorAll('.article-card');
    if (cards.length === 0) return;

    if (e.key === 'j' || e.key === 'J') {
      e.preventDefault();
      focusIndex = Math.min(focusIndex + 1, cards.length - 1);
      updateFocus();
    } else if (e.key === 'k' || e.key === 'K') {
      e.preventDefault();
      focusIndex = Math.max(focusIndex - 1, 0);
      updateFocus();
    } else if (e.key === 'Enter' && focusIndex >= 0) {
      e.preventDefault();
      toggleExpand(focusIndex);
    } else if (e.key === 'Escape') {
      cards.forEach(c => c.querySelector('.card-expanded').style.display = 'none');
    } else if ((e.key === 'r' || e.key === 'R') && focusIndex >= 0) {
      e.preventDefault();
      const id = cards[focusIndex].dataset.id;
      readSet.add(id);
      saveReadState();
      cards[focusIndex].classList.add('read');
    } else if ((e.key === 's' || e.key === 'S') && focusIndex >= 0) {
      e.preventDefault();
      const id = cards[focusIndex].dataset.id;
      const btn = cards[focusIndex].querySelector('.btn-save');
      if (savedSet.has(id)) { savedSet.delete(id); btn.classList.remove('saved'); btn.textContent = '\u2606'; }
      else { savedSet.add(id); btn.classList.add('saved'); btn.textContent = '\u2605'; }
      saveSavedState();
    }
  });

  function updateFocus() {
    const cards = articleList.querySelectorAll('.article-card');
    cards.forEach((c, i) => c.classList.toggle('focused', i === focusIndex));
    if (focusIndex >= 0 && cards[focusIndex]) {
      cards[focusIndex].scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }
  }

  // --- Event Listeners ---
  searchInput.addEventListener('input', () => { showCount = DEFAULT_SHOW; applyFilters(); });
  sortSelect.addEventListener('change', applyFilters);
  unreadToggle.addEventListener('change', applyFilters);
  officialToggle.addEventListener('change', () => {
    lsSet('officialOnly', officialToggle.checked);
    showCount = DEFAULT_SHOW;
    applyFilters();
  });
  showMoreBtn.addEventListener('click', () => { showCount += DEFAULT_SHOW; renderArticles(filteredArticles); });
  markAllReadBtn.addEventListener('click', () => {
    filteredArticles.forEach(a => readSet.add(a.id));
    saveReadState();
    applyFilters();
  });
  clearFiltersBtn.addEventListener('click', () => {
    searchInput.value = '';
    activeChips.clear();
    $$('.chip').forEach(c => c.classList.remove('active'));
    applyFilters();
  });
  randomPickBtn.addEventListener('click', () => {
    const disc = allArticles.filter(a => (a.categories || []).includes('Discovery'));
    if (disc.length === 0) return;
    const pick = disc[Math.floor(Math.random() * disc.length)];
    spotlightWrap.querySelector('.spotlight-card').outerHTML = `
      <div class="spotlight-card article-card" data-id="${pick.id}">
        <div class="card-header">
          <span class="source-badge">${escText(pick.source)}</span>
          <span class="card-title">${escText(pick.title)}</span>
        </div>
        <p style="margin-top:8px;font-size:0.85rem;color:var(--text-muted)">${escText(pick.summary || '')}</p>
        <div class="card-meta" style="margin-top:8px;">
          <span>${getTimeAgo(pick.published)}</span>
          <a class="btn-open" href="${escAttr(pick.url)}" target="_blank" rel="noopener noreferrer">Open article &#8599;</a>
        </div>
      </div>`;
  });

  // --- Utilities ---
  function getTimeAgo(dateStr) {
    if (!dateStr) return '';
    const diff = (Date.now() - new Date(dateStr).getTime()) / 1000;
    if (diff < 3600) return `${Math.round(diff / 60)}m ago`;
    if (diff < 86400) return `${Math.round(diff / 3600)}h ago`;
    return `${Math.round(diff / 86400)}d ago`;
  }

  function escText(str) {
    const el = document.createElement('span');
    el.textContent = str || '';
    return el.innerHTML;
  }

  function escAttr(str) {
    // Block javascript:/data: links coming from feed content.
    if (str && /^\s*(javascript|data|vbscript):/i.test(str)) return '#';
    return (str || '').replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }

  // --- Init ---
  initTheme();
  loadData();

  // Offline support + Home Screen install. Relative path keeps it scoped to this site.
  // Browsers only allow this on https or localhost; elsewhere it fails silently.
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('sw.js').catch(() => {});
  }

  // Coming back to the Home Screen app after a while: pick up the daily update.
  let hiddenAt = 0;
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) hiddenAt = Date.now();
    else if (hiddenAt && Date.now() - hiddenAt > 30 * 60 * 1000) loadData();
  });

})();
