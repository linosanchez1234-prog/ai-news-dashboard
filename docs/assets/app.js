/* ===== AI News Dashboard: client-side app ===== */
(function () {
  'use strict';

  // --- Constants ---
  const SCHEMA_VERSION = 2;
  const STORAGE_PREFIX = `ainews_v${SCHEMA_VERSION}_`;
  const DATA_URL = 'data/latest.json';
  const STALE_HOURS = 36;
  const SESSION_GAP_MS = 30 * 60 * 1000;   // away longer than this = a new visit
  const LABS_WINDOW_H = 48;
  const NEWS_PAGE = 12;
  const NEWS_PER_SOURCE_PER_DAY = 2;
  const EXPAND_MIN_EXTRA_CHARS = 60;       // expand only if the summary adds this much
  const OFFICIAL_DOMAINS = ['openai.com', 'anthropic.com', 'deepmind.google', 'blog.google', 'ai.google', 'ai.meta.com'];

  // --- State ---
  let allArticles = [];
  let videos = [];
  let extras = {};
  let storyById = new Map();   // story id -> {lead, members, sources, coverage}
  let hiddenIds = new Set();   // non-lead members: shown inside their story, not as separate cards
  let videosOpen = false;
  let byId = new Map();
  let lastUpdated = null;
  let feedsFailed = [];
  let currentTab = 'all';
  let newsLimit = NEWS_PAGE;
  let researchOpen = false;
  let lastTop = [];
  let focusIndex = -1;
  let baseline = null; // Set of article ids seen in the previous visit (null = first visit)

  // --- DOM ---
  const $ = (sel) => document.querySelector(sel);
  const searchInput = $('#searchInput');
  const lastUpdatedEl = $('#lastUpdated');
  const newCountEl = $('#newCount');
  const feedsAlert = $('#feedsAlert');
  const feedsBanner = $('#feedsBanner');
  const staleBanner = $('#staleBanner');
  const primaryTabs = $('#primaryTabs');
  const savedCountEl = $('#savedCount');
  const takeawaysEl = $('#takeaways');
  const takeawaysList = $('#takeawaysList');
  const resultInfo = $('#resultInfo');
  const loadingState = $('#loadingState');
  const emptyState = $('#emptyState');
  const emptyTitle = $('#emptyTitle');
  const emptyMessage = $('#emptyMessage');
  const articleList = $('#articleList');
  const refreshBtn = $('#refreshBtn');
  const themeToggle = $('#themeToggle');
  const jumpNav = $('#jumpNav');
  const sideNav = $('#sideNav');
  const railEl = $('#rail');
  const layoutBtn = $('#layoutBtn');
  const previewBtn = $('#previewBtn');
  const phonePreview = $('#phonePreview');
  const previewFrame = $('#previewFrame');
  const topicChipsEl = $('#topicChips');

  // --- Storage ---
  function lsGet(key, fallback) {
    try { const v = localStorage.getItem(STORAGE_PREFIX + key); return v ? JSON.parse(v) : fallback; }
    catch { return fallback; }
  }
  function lsSet(key, val) {
    try { localStorage.setItem(STORAGE_PREFIX + key, JSON.stringify(val)); } catch {}
  }
  let readSet = new Set(lsGet('read', []));
  let savedSet = new Set(lsGet('saved', []));
  const saveRead = () => lsSet('read', [...readSet].slice(-2000));
  const saveSaved = () => lsSet('saved', [...savedSet]);

  // --- Light personalization (CondenseIt-style, no AI): sources you open or save rank a bit
  // higher within each day. Counts halve every 30 days so old habits fade.
  let affinity = lsGet('affinity', { at: Date.now(), n: {} });
  (function decay() {
    const halfLives = (Date.now() - (affinity.at || Date.now())) / (30 * 86400000);
    if (halfLives > 0.1) {
      const f = Math.pow(0.5, halfLives);
      Object.keys(affinity.n).forEach(k => { affinity.n[k] *= f; if (affinity.n[k] < 0.05) delete affinity.n[k]; });
      affinity.at = Date.now();
      lsSet('affinity', affinity);
    }
  })();
  function bumpAffinity(source, w) {
    if (!source) return;
    affinity.n[source] = (affinity.n[source] || 0) + w;
    lsSet('affinity', affinity);
  }
  const affinityBoost = (a) => 4 * Math.log2(1 + (affinity.n[a.source] || 0));

  // --- Layout: Auto picks by screen width; Desktop/Compact force it. ---
  // Inside the phone preview (?frame=phone) the page always uses its natural phone layout.
  const IN_PREVIEW = new URLSearchParams(location.search).get('frame') === 'phone';
  const LAYOUTS = ['auto', 'desktop', 'compact'];
  const LAYOUT_LABEL = { auto: 'Auto', desktop: 'Desktop', compact: 'Compact' };
  let layoutPref = IN_PREVIEW ? 'auto' : lsGet('layout', 'auto');
  const isWide = () => !IN_PREVIEW && (layoutPref === 'desktop' ? innerWidth >= 900 : layoutPref === 'auto' && innerWidth >= 1180);
  function applyLayout() {
    const wide = isWide();
    const changed = document.body.classList.contains('layout-wide') !== wide;
    document.body.classList.toggle('layout-wide', wide);
    document.body.classList.toggle('in-preview', IN_PREVIEW);
    sideNav.hidden = !wide;
    if (!wide) railEl.hidden = true;
    layoutBtn.textContent = wide ? '\u25eb' : '\u25a5';
    layoutBtn.title = `Layout: ${LAYOUT_LABEL[layoutPref]} (click to switch)`;
    layoutBtn.setAttribute('aria-label', layoutBtn.title);
    return changed;
  }
  layoutBtn.addEventListener('click', () => {
    layoutPref = LAYOUTS[(LAYOUTS.indexOf(layoutPref) + 1) % LAYOUTS.length];
    lsSet('layout', layoutPref);
    applyLayout();
    render();
  });
  let resizeTimer;
  addEventListener('resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => { if (applyLayout() && allArticles.length) render(); }, 150);
  });
  previewBtn.addEventListener('click', () => {
    previewFrame.src = `${location.pathname}?frame=phone`;
    phonePreview.hidden = false;
    document.body.style.overflow = 'hidden';
  });
  function closePreview() { phonePreview.hidden = true; previewFrame.src = 'about:blank'; document.body.style.overflow = ''; }
  $('#previewClose').addEventListener('click', closePreview);
  phonePreview.addEventListener('click', (e) => { if (e.target === phonePreview) closePreview(); });

  // Desktop sidebar: tabs, section links, topics, layout. Replaces the jump bar and chips.
  function renderSideNav(parts) {
    if (!isWide()) return;
    const tabs = [['all', 'All'], ['labs', 'Labs'], ['saved', `Saved${savedSet.size ? ` <span class="tab-count">${savedSet.size}</span>` : ''}`]];
    sideNav.innerHTML = `
      <div class="side-group">
        ${tabs.map(([k, l]) => `<button class="side-tab${currentTab === k ? ' active' : ''}" data-side-tab="${k}">${l}</button>`).join('')}
      </div>
      ${parts && parts.length ? `<div class="side-label">Sections</div><div class="side-group">
        ${parts.map(p => `<button class="side-link" data-jump="${p.key}">${p.label}</button>`).join('')}</div>` : ''}
      ${currentTab === 'all' ? `<div class="side-label">Topics</div><div class="side-group">
        <button class="side-link${!topicFilter ? ' active' : ''}" data-topic="">All topics</button>
        ${TOPICS.map(t => `<button class="side-link${topicFilter === t.key ? ' active' : ''}" data-topic="${t.key}">${t.label}</button>`).join('')}</div>` : ''}
      <div class="side-label">Layout</div>
      <div class="seg">${LAYOUTS.map(l => `<button class="${layoutPref === l ? 'active' : ''}" data-layout="${l}">${LAYOUT_LABEL[l]}</button>`).join('')}</div>
      <button class="side-link" data-preview="1">\u{1F4F1} Phone preview</button>
      <div class="side-hints"><kbd>/</kbd> search <kbd>J</kbd><kbd>K</kbd> move <kbd>O</kbd> open <kbd>S</kbd> save</div>`;
  }

  // --- Theme ---
  function initTheme() {
    const saved = lsGet('theme', null);
    const theme = saved || (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
    document.body.setAttribute('data-theme', theme);
  }
  themeToggle.addEventListener('click', () => {
    const next = document.body.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    document.body.setAttribute('data-theme', next);
    lsSet('theme', next);
  });

  // --- "New since last visit" ---
  // We remember which article ids were in the data at your last visit. Anything not
  // in that set (and not yet opened) is new. Publish times can't be used for this:
  // the feed is fetched once a day, so a story published before your last visit may
  // only reach the dashboard after it.
  function startVisit(currentIds) {
    const now = Date.now();
    const lastActive = lsGet('lastActive', 0);
    if (now - lastActive > SESSION_GAP_MS) {
      const prev = lsGet('seenIds', null);
      lsSet('baseline', prev);
    }
    const b = lsGet('baseline', null);
    baseline = b ? new Set(b) : null;
    lsSet('seenIds', currentIds);
    lsSet('lastActive', now);
  }
  function isNew(a) {
    if (readSet.has(a.id)) return false;
    if (baseline) return !baseline.has(a.id);
    return Date.now() - new Date(a.published).getTime() < 24 * 3600000; // first visit: last 24h
  }

  // --- Data ---
  function isOfficial(a) {
    try {
      const host = new URL(a.url).hostname.toLowerCase();
      return OFFICIAL_DOMAINS.some(d => host === d || host.endsWith('.' + d));
    } catch { return false; }
  }

  async function loadData(force = false) {
    try {
      const res = await fetch(DATA_URL, { cache: force ? 'no-store' : 'default' });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      allArticles = (data.articles || []).map(a => ({ ...a, is_official: Boolean(a.is_official) || isOfficial(a) }));
      byId = new Map(allArticles.map(a => [a.id, a]));
      lastUpdated = data.last_updated;
      feedsFailed = data.feeds_failed || [];
      videos = (data.videos || []).filter(v => v.id && v.url);
      extras = data.extras || {};
      storyById = new Map((data.stories || []).map(st => [st.id, st]));
      hiddenIds = new Set();
      storyById.forEach(st => st.members.forEach(m => { if (m !== st.lead) hiddenIds.add(m); }));
      startVisit(allArticles.map(a => a.id));
      loadingState.hidden = true;
      render();
    } catch (err) {
      if (allArticles.length) return; // keep showing what we have
      loadingState.innerHTML = `<p class="error-text">Failed to load articles. ${escText(err.message)}</p>`;
    }
  }

  // --- Header ---
  function renderHeader() {
    if (lastUpdated) {
      const h = (Date.now() - new Date(lastUpdated)) / 3600000;
      lastUpdatedEl.textContent = h < 1 ? 'Updated just now' : h < 24 ? `Updated ${Math.round(h)}h ago` : `Updated ${Math.round(h / 24)}d ago`;
      lastUpdatedEl.title = new Date(lastUpdated).toLocaleString();
      staleBanner.hidden = h <= STALE_HOURS;
    }
    const n = allArticles.filter(a => !a.is_research && isNew(a)).length;
    newCountEl.hidden = !n;
    newCountEl.textContent = `${n} new`;

    feedsAlert.hidden = !feedsFailed.length;
    feedsAlert.textContent = `${feedsFailed.length} feed${feedsFailed.length === 1 ? '' : 's'} down`;
    feedsBanner.innerHTML = feedsFailed.length
      ? `Not updating: ${feedsFailed.map(f => `<strong>${escText(f.name)}</strong> (${escText(f.detail)})`).join(', ')}`
      : '';
    savedCountEl.textContent = savedSet.size || '';
  }
  feedsAlert.addEventListener('click', () => {
    feedsBanner.hidden = !feedsBanner.hidden;
    feedsAlert.setAttribute('aria-expanded', String(!feedsBanner.hidden));
  });

  // --- Top stories ---
  // News only, last 48h, one per source, at most one lab post, unopened stories first.
  function pickTop() {
    const pool = (hours) => {
      const cutoff = Date.now() - hours * 3600000;
      return allArticles.filter(a => !a.is_research && !a.is_aggregator && a.section !== 'voices' && !hiddenIds.has(a.id)
        && matchesTopic(a) && new Date(a.published).getTime() >= cutoff);
    };
    let cands = pool(48);
    if (cands.length < 3) cands = pool(24 * 7);
    cands.sort((x, y) => (readSet.has(x.id) - readSet.has(y.id)) || ((y.score || 0) - (x.score || 0)));
    const sources = new Set();
    let labs = 0;
    const top = [];
    for (const a of cands) {
      if (sources.has(a.source) || (a.is_official && labs >= 1)) continue;
      sources.add(a.source);
      if (a.is_official) labs++;
      top.push(a);
      if (top.length === 3) break;
    }
    return top;
  }

  function renderTop(show) {
    lastTop = show ? pickTop() : [];
    takeawaysEl.hidden = !lastTop.length;
    takeawaysList.innerHTML = lastTop.map((a, i) => {
      const blurb = firstSentence(a.summary, 150, a.title);
      return `
      <li class="takeaway">
        <a class="takeaway-link" href="${escAttr(a.url)}" target="_blank" rel="noopener noreferrer" data-open="${escAttr(a.id)}">
          ${safeImg(a.image) ? `<img class="takeaway-img" src="${escAttr(a.image)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.remove()">` : ''}
          <span class="takeaway-num">${i + 1}</span>
          <span class="takeaway-source">${avatarHTML(a, 'sm')}<span class="takeaway-source-name">${escText(shortSource(a.source))}</span>${a.is_official ? '<span class="official-badge">Lab</span>' : ''}${isNew(a) ? '<span class="new-badge">New</span>' : ''}</span>
          <span class="takeaway-title">${escText(a.title)}</span>
          ${a.why ? `<span class="takeaway-why"><b>Why it matters:</b> ${escText(a.why)}</span>` : blurb ? `<span class="takeaway-blurb">${escText(blurb)}</span>` : ''}
          ${a.angle ? `<span class="takeaway-angle"><b>Angle:</b> ${escText(a.angle)}</span>` : ''}
          <span class="takeaway-meta">${getTimeAgo(a.published)}${storyOf(a) ? ` · <span class="coverage">${storyOf(a).coverage} outlets</span>` : ''}</span>
        </a>
      </li>`;
    }).join('');
  }

  // --- Main render ---
  function render() {
    renderHeader();
    const query = searchInput.value.toLowerCase().trim();
    focusIndex = -1;
    if (currentTab === 'all' && !query) {
      renderTopicChips();
      renderTop(true);
      renderBriefing();
    } else {
      jumpNav.hidden = true;
      topicChipsEl.hidden = true;
      railEl.hidden = true;
      renderTop(false);
      renderFlat(query);
      renderSideNav(null);
    }
  }

  function sectionHead(title, count, extra = '') {
    return `<div class="section-head"><h2>${title}</h2>${count !== '' ? `<span class="section-count">${count}</span>` : ''}${extra}</div>`;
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

  const byRecent = (x, y) => new Date(y.published) - new Date(x.published);

  // --- Topics (keyword rules, no AI): filter chips on the All view ---
  const TOPICS = [
    { key: 'agents', label: 'Agents', re: /\b(agents?|agentic|mcp|tool use|computer use|autonomous|automation|copilot|assistant)\b/i },
    { key: 'models', label: 'Models', re: /\b(models?|gpt[-\s]?\d[\w.]*|claude|gemini|llama|qwen|deepseek|mistral|open[- ]weight|benchmark|reasoning|multimodal|frontier)\b/i },
    { key: 'business', label: 'Business', re: /\b(funding|raises?|raised|valuation|ipo|acquir\w*|revenue|pricing|customers?|enterprise|startups?|partnership|deal|market|sales|layoffs?|hiring|business)\b/i },
    { key: 'policy', label: 'Policy & safety', re: /\b(congress|senate|regulat\w*|laws?|lawsuit|court|policy|ban|copyright|privacy|safety|security|government|attorneys? general|ftc|national security)\b/i },
    { key: 'open', label: 'Open source', re: /\b(open[- ]source|open[- ]weights?|github|hugging ?face|weights|local|on[- ]device|self[- ]host\w*|gguf)\b/i },
    { key: 'devtools', label: 'Dev tools', re: /\b(api|sdk|developers?|coding|code|cli|ide|cursor|codex|framework|library|inference|rag|prompt)\b/i },
  ];
  let topicFilter = lsGet('topic', '');
  const textOf = (x) => `${x.title || ''} ${x.summary || x.description || x.task || ''}`;
  const matchesTopic = (x) => {
    if (!topicFilter) return true;
    const t = TOPICS.find(tp => tp.key === topicFilter);
    return t ? t.re.test(textOf(x)) : true;
  };

  // --- Collapsible sections (state remembered on this device) ---
  let collapsed = new Set(lsGet('collapsed', ['research']));
  function sectionWrap(key, title, count, body, extraHead = '', note = '') {
    const isCollapsed = collapsed.has(key);
    return `<section class="feed-section sec-${key}" id="sec-${key}">
      <div class="section-head">
        <button class="section-toggle" data-collapse="${key}" aria-expanded="${!isCollapsed}">
          <span class="chev">${isCollapsed ? '▸' : '▾'}</span><h2>${title}</h2>${count !== '' && count != null ? `<span class="section-count">${count}</span>` : ''}
        </button>
        ${note ? `<span class="section-note">${note}</span>` : ''}${extraHead}
      </div>
      ${isCollapsed ? '' : body}
    </section>`;
  }

  function renderJumpNav(parts) {
    jumpNav.hidden = false;
    jumpNav.innerHTML = parts.map(p => `<button class="jump" data-jump="${p.key}">${p.label}</button>`).join('');
  }
  function renderTopicChips() {
    topicChipsEl.hidden = false;
    topicChipsEl.innerHTML = `<button class="chip${!topicFilter ? ' active' : ''}" data-topic="">All topics</button>` +
      TOPICS.map(t => `<button class="chip${topicFilter === t.key ? ' active' : ''}" data-topic="${t.key}">${t.label}</button>`).join('');
  }

  function renderBriefing() {
    resultInfo.hidden = true;
    emptyState.hidden = true;
    const topIds = new Set(lastTop.map(a => a.id));
    const rest = allArticles.filter(a => !topIds.has(a.id) && !hiddenIds.has(a.id) && matchesTopic(a));
    const labsCutoff = Date.now() - LABS_WINDOW_H * 3600000;
    const labsPerDay = new Map();
    const labs = rest
      .filter(a => a.is_official && !a.is_prerelease && a.section !== 'voices' && new Date(a.published).getTime() >= labsCutoff)
      .sort(byRecent)
      .filter(a => {
        const key = `${a.source}|${dayLabel(a.published)}`;
        const n = (labsPerDay.get(key) || 0) + 1;
        labsPerDay.set(key, n);
        return n <= NEWS_PER_SOURCE_PER_DAY;
      });

    // News: by day; within a day, coverage/score plus a small boost for sources you open.
    // At most N per source per day so one prolific blog can't dominate.
    const perDay = new Map();
    const dayKey = (a) => new Date(a.published).toDateString();
    const news = rest.filter(a => !a.is_official && !a.is_research && a.section !== 'voices')
      .sort((x, y) => (new Date(dayKey(y)) - new Date(dayKey(x))) || ((y.score || 0) + affinityBoost(y)) - ((x.score || 0) + affinityBoost(x)))
      .filter(a => {
        const key = `${a.source}|${dayLabel(a.published)}`;
        const n = (perDay.get(key) || 0) + 1;
        perDay.set(key, n);
        return n <= NEWS_PER_SOURCE_PER_DAY;
      });
    const voices = rest.filter(a => a.section === 'voices').sort(byRecent).slice(0, 6);
    const research = rest.filter(a => a.is_research).sort(byRecent);
    const discussions = (extras.discussions || []).filter(matchesTopic);
    const repos = (extras.repos || []).filter(matchesTopic);
    const models = (extras.models || []).filter(m => !topicFilter || ['models', 'open'].includes(topicFilter));
    const podcasts = (extras.podcasts || []).filter(matchesTopic);

    let i = 0;
    const parts = [];
    const add = (key, label, html) => { if (html) parts.push({ key, label, html }); };

    add('watch', 'Watch', renderWatch());
    add('labs', 'Labs', sectionWrap('labs', 'From the labs', labs.length || '',
      labs.length ? labs.map(a => cardHTML(a, i++)).join('') : `<p class="section-empty">No new lab posts in the last ${LABS_WINDOW_H} hours.</p>`,
      '<button class="section-link" data-goto="labs">All lab posts →</button>'));

    if (news.length) {
      const shown = news.slice(0, newsLimit);
      let lastDay = '';
      let body = '';
      shown.forEach(a => {
        const day = dayLabel(a.published);
        if (day !== lastDay) { body += `<div class="day-label">${day}</div>`; lastDay = day; }
        body += cardHTML(a, i++);
      });
      body += news.length > shown.length
        ? `<button class="btn-more" data-more="news">Show ${Math.min(NEWS_PAGE, news.length - shown.length)} more</button>`
        : '<p class="section-empty">You’re caught up.</p>';
      add('news', 'News', sectionWrap('news', 'In the news', '', body));
    }
    if (discussions.length) {
      add('discuss', 'Discussions', sectionWrap('discuss', 'Discussions', discussions.length,
        `<div class="compact-list">${discussions.map(discussionRow).join('')}</div>`, '', 'Hacker News, last 48h'));
    }
    if (repos.length || models.length) {
      add('tools', 'Tools', sectionWrap('tools', 'Tools & models', '', toolsBody(repos, models), '', 'New on GitHub and Hugging Face'));
    }
    if (podcasts.length) {
      add('pods', 'Listen', sectionWrap('pods', 'Listen', '', `<div class="pod-list">${podcasts.slice(0, 8).map(podcastCard).join('')}</div>`, '', 'Plays right here'));
    }
    if (voices.length) {
      add('voices', 'Voices', sectionWrap('voices', 'Voices', voices.length, voices.map(a => cardHTML(a, i++)).join(''), '', 'Analysis from people worth reading'));
    }
    if (research.length) {
      add('research', 'Research', sectionWrap('research', 'Research papers', research.length,
        `<div class="compact-list">${research.map(a => cardHTML(a, i++)).join('')}</div>`));
    }
    const nav = [...(lastTop.length ? [{ key: 'top', label: 'Top stories' }] : []), ...parts];
    if (isWide()) {
      // Desktop: media and signals live in the right rail; reading stays in the main column.
      const RAIL = ['watch', 'discuss', 'tools', 'pods'];
      const main = parts.filter(p => !RAIL.includes(p.key));
      const rail = RAIL.map(k => parts.find(p => p.key === k)).filter(Boolean);
      articleList.innerHTML = main.map(p => p.html).join('') || '<p class="section-empty">Nothing matches this topic today. Try "All topics".</p>';
      railEl.innerHTML = rail.map(p => p.html).join('');
      railEl.hidden = !rail.length;
      jumpNav.hidden = true;
      topicChipsEl.hidden = true;
      renderSideNav(nav);
    } else {
      articleList.innerHTML = parts.map(p => p.html).join('') ||
        '<p class="section-empty">Nothing matches this topic today. Try "All topics".</p>';
      renderJumpNav(nav);
    }
  }

  // --- Discussions (Hacker News) ---
  function domainOf(url) { try { return new URL(url).hostname.replace(/^www\./, ''); } catch { return ''; } }
  function discussionRow(h) {
    const read = readSet.has(h.id);
    return `<div class="disc-row${read ? ' read' : ''}">
      <a class="disc-title" href="${escAttr(h.url)}" target="_blank" rel="noopener noreferrer" data-open="${escAttr(h.id)}">${escText(h.title)}</a>
      <div class="card-meta"><span class="disc-points">▲ ${h.points}</span><span>·</span>
        <a class="disc-link" href="${escAttr(h.discussion_url)}" target="_blank" rel="noopener noreferrer" data-open="${escAttr(h.id)}">${h.comments} comments</a>
        <span>·</span><span>${escText(domainOf(h.url))}</span><span>·</span><span>${getTimeAgo(h.published)}</span></div>
    </div>`;
  }

  // --- Tools: new GitHub repos and trending Hugging Face models ---
  function toolsBody(repos, models) {
    const repoRows = repos.map(r => `
      <a class="tool-row" href="${escAttr(r.url)}" target="_blank" rel="noopener noreferrer" data-open="${escAttr(r.id)}">
        <span class="tool-name">${escText(r.title)}</span>
        ${r.description ? `<span class="tool-desc">${escText(r.description)}</span>` : ''}
        <span class="tool-meta">★ ${fmtViews(r.stars)}${r.language ? ` · ${escText(r.language)}` : ''} · created ${getTimeAgo(r.published)}</span>
      </a>`).join('');
    const modelRows = models.map(m => `
      <a class="tool-row" href="${escAttr(m.url)}" target="_blank" rel="noopener noreferrer" data-open="${escAttr(m.id)}">
        <span class="tool-name">${escText(m.title)}</span>
        <span class="tool-meta">${m.task ? `${escText(m.task)} · ` : ''}♥ ${fmtViews(m.likes)} · ${fmtViews(m.downloads)} downloads</span>
      </a>`).join('');
    return `<div class="tools-grid">
      ${repoRows ? `<div><div class="sub-label">New repos gaining stars</div><div class="compact-list">${repoRows}</div></div>` : ''}
      ${modelRows ? `<div><div class="sub-label">Trending models</div><div class="compact-list">${modelRows}</div></div>` : ''}
    </div>`;
  }

  // --- Podcasts: play inside the app ---
  function fmtDuration(d) {
    if (!d) return '';
    if (/^\d+$/.test(d)) { const s = +d; return s >= 3600 ? `${Math.floor(s / 3600)}h ${Math.round((s % 3600) / 60)}m` : `${Math.round(s / 60)} min`; }
    const p = d.split(':').map(Number);
    if (p.length === 3) return `${p[0]}h ${p[1]}m`;
    if (p.length === 2) return `${p[0]} min`;
    return d;
  }
  function podcastCard(p) {
    const read = readSet.has(p.id);
    const art = /^https:\/\//.test(p.artwork || '') ? p.artwork : '';
    const canPlay = /^https:\/\//.test(p.audio || '');
    return `<div class="pod-card${read ? ' read' : ''}">
      ${art ? `<img class="pod-art" src="${escAttr(art)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : ''}
      <div class="pod-body">
        <div class="card-meta top"><span class="card-source">${escText(p.show)}</span><span>·</span><span>${getTimeAgo(p.published)}</span>${p.duration ? `<span>· ${escText(fmtDuration(p.duration))}</span>` : ''}</div>
        <div class="pod-title">${escText(p.title)}</div>
        <div class="pod-actions">
          ${canPlay ? `<button class="btn-listen" data-listen="${escAttr(p.id)}">▶ Play here</button>` : ''}
          <a class="pod-link" href="${escAttr(p.url)}" target="_blank" rel="noopener noreferrer" data-open="${escAttr(p.id)}">Episode page ↗</a>
        </div>
      </div>
    </div>`;
  }

  // --- Watch: best video per lens (Sell / Build / Frontier) ---
  // Ranked in the pipeline by views relative to the channel's own normal.
  const BUCKETS = [
    { key: 'Sell', label: 'Selling' },
    { key: 'Build', label: 'Building' },
    { key: 'Frontier', label: 'Frontier' },
  ];
  const watchedKey = (v) => `yt:${v.id}`;
  function pickVideos() {
    const pool = videos.filter(matchesTopic);
    // Unwatched first, then by outperformance; one per channel in the top picks.
    const sorted = [...pool].sort((a, b) =>
      (readSet.has(watchedKey(a)) - readSet.has(watchedKey(b))) || (b.outperformance - a.outperformance));
    const used = new Set();
    const picks = [];
    for (const b of BUCKETS) {
      const v = sorted.find(x => x.bucket === b.key && !used.has(x.channel));
      if (v) { picks.push(v); used.add(v.channel); }
    }
    const perChannel = new Map();
    const more = sorted.filter(v => !picks.includes(v)).filter(v => {
      const n = (perChannel.get(v.channel) || 0) + 1;
      perChannel.set(v.channel, n);
      return n <= 2;
    }).slice(0, 9);
    return { picks, more };
  }
  function fmtViews(n) {
    if (n >= 1e6) return `${(n / 1e6).toFixed(n >= 1e7 ? 0 : 1)}M`;
    if (n >= 1e3) return `${Math.round(n / 1e3)}k`;
    return String(n || 0);
  }
  function videoCard(v) {
    const label = (BUCKETS.find(b => b.key === v.bucket) || {}).label || v.bucket;
    const watched = readSet.has(watchedKey(v));
    const lift = v.outperformance >= 1.5 ? `${v.outperformance.toFixed(1)}× usual views` : `${fmtViews(v.views)} views`;
    const thumb = /^https:\/\/i\d?\.ytimg\.com\//.test(v.thumbnail || '') ? v.thumbnail : '';
    return `
      <div class="video-card${watched ? ' read' : ''}">
        <button class="video-thumb" data-play="${escAttr(v.id)}" aria-label="Play here: ${escAttr(v.title)}">
          ${thumb ? `<img src="${escAttr(thumb)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : ''}
          <span class="video-bucket">${escText(label)}</span><span class="play-btn" aria-hidden="true">▶</span>
        </button>
        <a class="video-body" href="${escAttr(v.url)}" target="_blank" rel="noopener noreferrer" data-open="${escAttr(watchedKey(v))}">
          <span class="video-title">${escText(v.title)}</span>
          <span class="video-meta">${escText(v.channel)} · ${getTimeAgo(v.published)}</span>
          <span class="video-lift">${lift}${watched ? ' · watched' : ''}</span>
        </a>
      </div>`;
  }
  function renderWatch() {
    if (!videos.length) return '';
    const { picks, more } = pickVideos();
    if (!picks.length) return '';
    const body = `<div class="video-row">${picks.map(videoCard).join('')}</div>
      ${more.length ? `<button class="btn-more" data-more="videos">${videosOpen ? 'Hide' : `${more.length} more videos`}</button>` : ''}
      ${videosOpen ? `<div class="video-grid">${more.map(videoCard).join('')}</div>` : ''}`;
    return sectionWrap('watch', 'Watch', '', body, '', 'Tap a thumbnail to play here');
  }

  function renderFlat(query) {
    let items = allArticles;
    if (currentTab === 'labs') items = items.filter(a => a.is_official);
    if (currentTab === 'saved') items = items.filter(a => savedSet.has(a.id));
    if (query) {
      const terms = query.split(/\s+/).filter(Boolean);
      items = items.filter(a => {
        const hay = `${a.title} ${a.summary || ''} ${a.source}`.toLowerCase();
        return terms.every(t => hay.includes(t));
      });
    }
    if (!query) items = items.filter(a => !hiddenIds.has(a.id));
    items = [...items].sort(byRecent);

    const label = currentTab === 'labs' ? 'lab posts' : currentTab === 'saved' ? 'saved' : 'results';
    resultInfo.hidden = !items.length;
    resultInfo.textContent = `${items.length} ${label}${query ? ` for “${searchInput.value.trim()}”` : ''}`;

    if (!items.length) {
      articleList.innerHTML = '';
      emptyState.hidden = false;
      emptyTitle.textContent = query ? 'Nothing matches your search' : currentTab === 'saved' ? 'No saved stories yet' : 'No articles';
      emptyMessage.textContent = query ? 'Try other keywords.' : currentTab === 'saved' ? 'Tap ☆ on any story to keep it here.' : 'Check back later.';
      return;
    }
    emptyState.hidden = true;
    const research = items.filter(a => a.is_research);
    const rest = items.filter(a => !a.is_research);
    let i = 0;
    let html = rest.map(a => cardHTML(a, i++)).join('');
    if (research.length) {
      html += `<section class="feed-section">${sectionHead('Research papers', research.length)}<div class="compact-list">${research.map(a => cardHTML(a, i++)).join('')}</div></section>`;
    }
    articleList.innerHTML = html;
  }

  // --- Cards ---
  const SOURCE_INITIALS = {
    'OpenAI Blog': 'OA', 'Anthropic Blog': 'A', 'Google DeepMind': 'DM', 'Google AI Blog': 'G',
    'Meta AI Blog': 'M', 'TechCrunch AI': 'TC', 'The Verge AI': 'V', 'MIT Tech Review': 'MIT',
    'Wired AI': 'W', 'Ars Technica': 'Ars', 'VentureBeat AI': 'VB', 'Hugging Face Blog': 'HF',
    'Simon Willison': 'SW', 'The Rundown AI': 'R', "Ben's Bites": 'BB', 'Hacker News AI': 'HN',
  };
  const SOURCE_COLORS = {
    'OpenAI Blog': '#10a37f', 'Anthropic Blog': '#c2603d', 'Google DeepMind': '#0b7f86', 'Google AI Blog': '#1a73e8',
    'Meta AI Blog': '#0866ff', 'TechCrunch AI': '#0a8a00', 'The Verge AI': '#5b21ff', 'MIT Tech Review': '#a31f34',
    'Wired AI': '#1f1f1f', 'Ars Technica': '#e8590c', 'VentureBeat AI': '#7c2d12', 'Hugging Face Blog': '#d97706',
    'Simon Willison': '#475569', 'The Rundown AI': '#db2777', "Ben's Bites": '#9333ea', 'Hacker News AI': '#f97316',
  };
  function shortSource(name) { return (name || '').replace(/\s+(Blog|AI)$/i, '') || name; }
  function sourceHue(name) { let h = 0; for (const c of name || '') h = (h * 31 + c.charCodeAt(0)) % 360; return h; }
  function avatarHTML(a, size = '') {
    const name = a.source || '';
    const initials = SOURCE_INITIALS[name] || name.split(/\s+/).slice(0, 2).map(w => w[0]).join('').toUpperCase();
    const bg = SOURCE_COLORS[name] || `hsl(${sourceHue(name)} 50% 42%)`;
    return `<span class="avatar ${size}" style="background:${bg}" aria-hidden="true">${escText(initials)}</span>`;
  }

  const safeImg = (u) => /^https:\/\/[^\s"'<>]+$/.test(u || '');
  function storyOf(a) { return a.story_id ? storyById.get(a.story_id) : null; }

  function cleanSummary(a) {
    return (a.summary || '').replace(/^arXiv:\S+\s+Announce Type:\s*\w+\s*Abstract:\s*/i, '').replace(/\s+/g, ' ').trim();
  }
  function firstSentence(text, max = 200, title = '') {
    let t = (text || '').replace(/\s+/g, ' ').trim();
    if (!t || /^arXiv:/i.test(t)) return '';
    if (/^(portrait|photo|image|illustration|screenshot) of\b/i.test(t)) return '';
    t = t.replace(/^(release|news|update):\s*/i, '');
    const tl = (title || '').trim().toLowerCase();
    if (tl && t.toLowerCase().startsWith(tl)) t = t.slice(tl.length).replace(/^[\s:.\-–—]+/, '');
    if (!t) return '';
    const first = t.split(/(?<=[.!?])\s+/)[0];
    return first.length > max ? first.slice(0, max - 3).replace(/\s+\S*$/, '') + '…' : first;
  }

  function cardHTML(a, index) {
    const read = readSet.has(a.id);
    const saved = savedSet.has(a.id);
    const fresh = isNew(a);
    const summary = cleanSummary(a);
    const saveBtn = `<button class="btn-save${saved ? ' saved' : ''}" data-save="${escAttr(a.id)}" aria-label="${saved ? 'Unsave' : 'Save'}" aria-pressed="${saved}">${saved ? '★' : '☆'}</button>`;

    if (a.is_research) {
      return `
      <div class="article-card compact expandable${read ? ' read' : ''}" data-index="${index}" data-id="${escAttr(a.id)}">
        <div class="compact-row">
          <div class="card-body">
            <span class="card-title">${escText(a.title)}</span>
            <div class="card-meta"><span>${escText(a.source)}</span><span>·</span><span>${getTimeAgo(a.published)}</span></div>
          </div>
          <span class="card-actions">${saveBtn}</span>
        </div>
        <div class="card-expanded" hidden>
          <p>${escText(summary || 'No abstract available.')}</p>
          <a class="btn-read" href="${escAttr(a.url)}" target="_blank" rel="noopener noreferrer" data-open="${escAttr(a.id)}">Read paper ↗</a>
        </div>
      </div>`;
    }

    const preview = firstSentence(a.summary, 200, a.title);
    const story = storyOf(a);
    const others = story ? story.members.filter(m => m !== a.id).map(m => byId.get(m)).filter(Boolean) : [];
    // Expand when there's more to see: a longer summary, or other outlets' coverage.
    const expandable = others.length > 0 || summary.length - preview.length >= EXPAND_MIN_EXTRA_CHARS;
    const covered = a.also_covered_by || [];

    return `
      <div class="article-card${read ? ' read' : ''}${expandable ? ' expandable' : ''}" data-index="${index}" data-id="${escAttr(a.id)}">
        ${avatarHTML(a)}
        <div class="card-body">
          <div class="card-meta top">
            <span class="card-source">${escText(shortSource(a.source))}</span>
            <span>·</span><span>${getTimeAgo(a.published)}</span>
            ${fresh ? '<span class="new-badge">New</span>' : ''}
            ${a.is_official ? '<span class="official-badge">Lab</span>' : ''}
            ${story ? `<span class="coverage-badge" title="${escAttr(story.sources.join(', '))}">${story.coverage} outlets</span>` : ''}
          </div>
          <a class="card-title" href="${escAttr(a.url)}" target="_blank" rel="noopener noreferrer" data-open="${escAttr(a.id)}" tabindex="-1">${escText(a.title)}</a>
          ${a.why ? `<div class="card-why"><b>Why it matters:</b> ${escText(a.why)}</div>` : preview ? `<div class="card-preview">${escText(preview)}</div>` : ''}
          ${a.angle ? `<div class="card-angle"><b>Angle:</b> ${escText(a.angle)}</div>` : ''}
          ${covered.length ? `<div class="card-covered">Also in ${escText(covered.slice(0, 3).join(', '))}${covered.length > 3 ? ` +${covered.length - 3}` : ''}</div>` : ''}
          ${expandable ? `<div class="card-expanded" hidden>
            ${summary.length - preview.length >= EXPAND_MIN_EXTRA_CHARS || a.why ? `<p>${escText(summary)}</p>` : ''}
            ${others.length ? `<div class="more-coverage"><span class="more-label">More coverage</span>${others.map(o => `
              <a href="${escAttr(o.url)}" target="_blank" rel="noopener noreferrer" data-open="${escAttr(o.id)}">${avatarHTML(o, 'sm')}<span><b>${escText(shortSource(o.source))}</b> ${escText(o.title)}</span></a>`).join('')}</div>` : ''}
            <a class="btn-read" href="${escAttr(a.url)}" target="_blank" rel="noopener noreferrer" data-open="${escAttr(a.id)}">Read article ↗</a>
          </div>` : ''}
        </div>
        ${safeImg(a.image) ? `<img class="card-thumb" src="${escAttr(a.image)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.remove()">` : ''}
        <span class="card-actions">
          ${saveBtn}
          ${expandable ? '<span class="chev" aria-hidden="true">▾</span>' : '<span class="ext" aria-hidden="true">↗</span>'}
        </span>
      </div>`;
  }

  // --- Interaction ---
  function markRead(id) {
    if (!id || readSet.has(id)) return;
    bumpAffinity(byId.get(id)?.source, 1);
    readSet.add(id);
    saveRead();
    document.querySelectorAll(`.article-card[data-id="${CSS.escape(id)}"]`).forEach(c => c.classList.add('read'));
    document.querySelectorAll(`.video-card[data-open="${CSS.escape(id)}"]`).forEach(c => c.classList.add('read'));
    document.querySelectorAll(`.article-card[data-id="${CSS.escape(id)}"] .new-badge`).forEach(b => b.remove());
    const n = allArticles.filter(a => !a.is_research && isNew(a)).length;
    newCountEl.hidden = !n;
    newCountEl.textContent = `${n} new`;
  }

  function openArticle(card) {
    const a = byId.get(card.dataset.id);
    if (!a) return;
    markRead(a.id);
    window.open(a.url, '_blank', 'noopener');
  }

  function toggleCard(card, forceOpen) {
    const exp = card.querySelector('.card-expanded');
    if (!exp) { openArticle(card); return; }
    const open = forceOpen ?? exp.hidden;
    articleList.querySelectorAll('.article-card.expanded').forEach(c => {
      if (c !== card) { c.classList.remove('expanded'); c.querySelector('.card-expanded').hidden = true; }
    });
    exp.hidden = !open;
    card.classList.toggle('expanded', open);
    if (open) markRead(card.dataset.id);
  }

  function toggleSave(id, btn) {
    if (savedSet.has(id)) savedSet.delete(id); else { savedSet.add(id); bumpAffinity(byId.get(id)?.source, 2); }
    saveSaved();
    const on = savedSet.has(id);
    document.querySelectorAll(`[data-save="${CSS.escape(id)}"]`).forEach(b => {
      b.classList.toggle('saved', on); b.textContent = on ? '★' : '☆';
      b.setAttribute('aria-pressed', String(on)); b.setAttribute('aria-label', on ? 'Unsave' : 'Save');
    });
    savedCountEl.textContent = savedSet.size || '';
  }

  document.addEventListener('click', (e) => {
    const save = e.target.closest('[data-save]');
    if (save) { e.preventDefault(); e.stopPropagation(); toggleSave(save.dataset.save, save); return; }

    const sideTab = e.target.closest('[data-side-tab]');
    if (sideTab) { selectTab(sideTab.dataset.sideTab); return; }
    const lay = e.target.closest('[data-layout]');
    if (lay) { layoutPref = lay.dataset.layout; lsSet('layout', layoutPref); applyLayout(); render(); return; }
    if (e.target.closest('[data-preview]')) { previewBtn.click(); return; }
    const col = e.target.closest('[data-collapse]');
    if (col) {
      const k = col.dataset.collapse;
      if (collapsed.has(k)) collapsed.delete(k); else collapsed.add(k);
      lsSet('collapsed', [...collapsed]);
      renderBriefing();
      return;
    }
    const jump = e.target.closest('[data-jump]');
    if (jump) {
      const k = jump.dataset.jump;
      if (collapsed.has(k)) { collapsed.delete(k); lsSet('collapsed', [...collapsed]); renderBriefing(); }
      const el = k === 'top' ? takeawaysEl : document.getElementById(`sec-${k}`);
      if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
      return;
    }
    const topic = e.target.closest('[data-topic]');
    if (topic) {
      topicFilter = topic.dataset.topic;
      lsSet('topic', topicFilter);
      newsLimit = NEWS_PAGE;
      render();
      return;
    }
    const play = e.target.closest('[data-play]');
    if (play) {
      const vid = play.dataset.play;
      if (!/^[\w-]{6,20}$/.test(vid)) return;
      const box = document.createElement('div');
      box.className = 'video-thumb playing';
      box.innerHTML = `<iframe src="https://www.youtube-nocookie.com/embed/${vid}?autoplay=1&playsinline=1&rel=0" title="YouTube video"
        allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowfullscreen referrerpolicy="strict-origin-when-cross-origin"></iframe>`;
      play.replaceWith(box);
      markRead(`yt:${vid}`);
      return;
    }
    const listen = e.target.closest('[data-listen]');
    if (listen) {
      const ep = (extras.podcasts || []).find(p => p.id === listen.dataset.listen);
      if (!ep || !/^https:\/\//.test(ep.audio)) return;
      const audio = document.createElement('audio');
      audio.controls = true; audio.autoplay = true; audio.preload = 'auto'; audio.src = ep.audio;
      audio.className = 'pod-audio';
      listen.replaceWith(audio);
      markRead(ep.id);
      return;
    }
    const more = e.target.closest('[data-more]');
    if (more) {
      if (more.dataset.more === 'news') newsLimit += NEWS_PAGE;
      if (more.dataset.more === 'research') researchOpen = !researchOpen;
      if (more.dataset.more === 'videos') videosOpen = !videosOpen;
      renderBriefing();
      return;
    }
    const go = e.target.closest('[data-goto]');
    if (go) { selectTab(go.dataset.goto); window.scrollTo({ top: 0, behavior: 'smooth' }); return; }

    // Links: let the browser open them, just record the read.
    const link = e.target.closest('a[data-open]');
    if (link) {
      const card = link.closest('.article-card');
      // Title link on an expandable card expands instead of leaving the page.
      if (card && card.classList.contains('expandable') && link.classList.contains('card-title')) {
        e.preventDefault(); toggleCard(card); return;
      }
      markRead(link.dataset.open);
      return;
    }

    const card = e.target.closest('.article-card');
    if (card && articleList.contains(card)) toggleCard(card);
  });

  // --- Tabs & search ---
  function selectTab(tab) {
    currentTab = tab;
    primaryTabs.querySelectorAll('.tab-btn').forEach(b => {
      const on = b.dataset.tab === tab;
      b.classList.toggle('active', on); b.setAttribute('aria-selected', String(on));
    });
    newsLimit = NEWS_PAGE;
    render();
  }
  primaryTabs.addEventListener('click', (e) => {
    const btn = e.target.closest('.tab-btn');
    if (btn) selectTab(btn.dataset.tab);
  });
  let searchTimer;
  searchInput.addEventListener('input', () => { clearTimeout(searchTimer); searchTimer = setTimeout(render, 120); });

  refreshBtn.addEventListener('click', async () => {
    refreshBtn.classList.add('spinning'); refreshBtn.disabled = true;
    await loadData(true);
    refreshBtn.classList.remove('spinning'); refreshBtn.disabled = false;
  });

  // --- Keyboard (shown only when a keyboard/trackpad is attached) ---
  document.addEventListener('keydown', (e) => {
    if (e.target.tagName === 'INPUT') {
      if (e.key === 'Escape') { searchInput.value = ''; searchInput.blur(); render(); }
      return;
    }
    if (e.key === '/') { e.preventDefault(); searchInput.focus(); return; }
    const cards = [...articleList.querySelectorAll('.article-card')];
    if (!cards.length) return;
    const k = e.key.toLowerCase();
    if (k === 'j' || k === 'k') {
      e.preventDefault();
      focusIndex = k === 'j' ? Math.min(focusIndex + 1, cards.length - 1) : Math.max(focusIndex - 1, 0);
      cards.forEach((c, i) => c.classList.toggle('focused', i === focusIndex));
      cards[focusIndex].scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    } else if (e.key === 'Enter' && focusIndex >= 0) {
      e.preventDefault(); toggleCard(cards[focusIndex]);
    } else if (k === 'o' && focusIndex >= 0) {
      e.preventDefault(); openArticle(cards[focusIndex]);
    } else if (k === 's' && focusIndex >= 0) {
      e.preventDefault(); toggleSave(cards[focusIndex].dataset.id);
    } else if (e.key === 'Escape') {
      cards.forEach(c => { c.classList.remove('expanded'); const x = c.querySelector('.card-expanded'); if (x) x.hidden = true; });
    }
  });

  // --- Utilities ---
  function getTimeAgo(dateStr) {
    if (!dateStr) return '';
    const diff = Math.max(0, (Date.now() - new Date(dateStr).getTime()) / 1000);
    if (diff < 3600) return `${Math.max(1, Math.round(diff / 60))}m ago`;
    if (diff < 86400) return `${Math.round(diff / 3600)}h ago`;
    return `${Math.round(diff / 86400)}d ago`;
  }
  function escText(str) {
    const el = document.createElement('span');
    el.textContent = str == null ? '' : String(str);
    return el.innerHTML;
  }
  function escAttr(str) {
    if (str && /^\s*(javascript|data|vbscript):/i.test(str)) return '#';
    return String(str || '').replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }

  // --- Init ---
  initTheme();
  applyLayout();
  loadData();

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('sw.js').catch(() => {});
  }

  // Track activity for "new since last visit"; reload data when returning after a while.
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) { lsSet('lastActive', Date.now()); return; }
    if (Date.now() - lsGet('lastActive', 0) > SESSION_GAP_MS) loadData();
  });
  setInterval(() => { if (!document.hidden) lsSet('lastActive', Date.now()); }, 60000);
})();
