(function () {
  'use strict';

  const DATA = window.OBEDY || { restaurants: [], generated_at: '' };
  const CITY_KEY = DATA.city || window.OBEDY_CITY || 'kosice';
  const CITY_NAME = DATA.city_name || 'Košice';
  const REST = DATA.restaurants || [];
  const DAY_SHORT = ['Ne', 'Po', 'Ut', 'St', 'Št', 'Pi', 'So'];

  const pad = n => String(n).padStart(2, '0');
  const now = new Date();
  const TODAY = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  const TOMORROW = (() => { const t = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1); return `${t.getFullYear()}-${pad(t.getMonth() + 1)}-${pad(t.getDate())}`; })();
  const d = iso => new Date(iso + 'T12:00:00');

  const CLOSED = /^(zatvoren[éý]|dnes zatvoren[éý]|zavret[éý]|closed)[.!]*$/i;
  const hasMenu = (r, iso) => {
    const day = r.days && r.days[iso];
    if (!day || !day.groups) return false;
    return day.groups.some(g =>
      g.dishes && g.dishes.some(d => d.name && !CLOSED.test(String(d.name).trim())));
  };

  const DATES = [...new Set(
    REST.flatMap(r => Object.keys(r.days || {}).filter(iso => hasMenu(r, iso)))
  )].sort();

  // predvolený deň je vždy dnešok (staršie dni sa nezobrazujú)
  const QP = new URLSearchParams(location.search);
  const state = {
    date: TODAY,
    mode: QP.get('mode') === 'fav' ? 'fav' : 'all',
    maxPrice: (QP.get('cena') && !isNaN(parseFloat(QP.get('cena')))) ? parseFloat(QP.get('cena')) : null,
    query: QP.get('q') || '',
    veg: QP.get('veg') === '1',
    salad: QP.get('salad') === '1',
    sun: QP.get('sun') === '1',
    openNow: QP.get('open') === '1',
    allergen: QP.get('alergen') || '',
  };
  {
    const qd = QP.get('den') || QP.get('d') || '';
    if (/^\d{4}-\d{2}-\d{2}$/.test(qd) && DATES.includes(qd)) state.date = qd;
  }
  // ak mesto nemá menu na dnes, vyber najbližší deň s menu; ak nemá nič v budúcnosti, ukáž posledné dostupné (s hláškou)
  if (!DATES.includes(state.date)) {
    const next = DATES.find(iso => iso >= TODAY);
    if (next) state.date = next;
    else if (DATES.length) state.date = DATES[DATES.length - 1];
  }
  let animateNext = true;
  let pendingHighlight = QP.get('r') || '';
  const wantRoll = QP.get('roll') === '1';
  const expandedCards = new Set();

  // poloha firmy (voliteľná) – vzdialenosti sa počítajú od nej; ukladá sa pre každé mesto zvlášť
  const LOC_KEY = 'obedy-kosice-origin-' + CITY_KEY;
  let origin = null;
  try { origin = JSON.parse(localStorage.getItem(LOC_KEY) || 'null'); } catch (e) { origin = null; }
  function kmBetween(a, b) {
    const R = 6371, rad = Math.PI / 180;
    const dLat = (b[0] - a[0]) * rad, dLon = (b[1] - a[1]) * rad;
    const la1 = a[0] * rad, la2 = b[0] * rad;
    const h = Math.sin(dLat / 2) ** 2 + Math.cos(la1) * Math.cos(la2) * Math.sin(dLon / 2) ** 2;
    return 2 * R * Math.asin(Math.sqrt(h));
  }
  function distOf(r) {
    if (origin && typeof r.lat === 'number') return kmBetween([origin.lat, origin.lon], [r.lat, r.lon]);
    return typeof r.dist_km === 'number' ? r.dist_km : null;
  }

  const THEME_KEY = 'obedy-kosice-theme2';
  const themeBtn = document.getElementById('themeBtn');
  const SUN_SVG = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"></circle><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"></path></svg>';
  const MOON_SVG = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3 7 7 0 0 0 21 12.8z"></path></svg>';
  function applyTheme(t) {
    document.documentElement.dataset.theme = t;
    themeBtn.innerHTML = t === 'dark' ? SUN_SVG : MOON_SVG;
    themeBtn.title = t === 'dark' ? 'Prepnúť na svetlú tému' : 'Prepnúť na tmavú tému';
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', t === 'dark' ? '#0b100d' : '#f2f4f0');
  }
  applyTheme((() => { try { return localStorage.getItem(THEME_KEY) || 'light'; } catch (e) { return 'light'; } })());
  themeBtn.addEventListener('click', () => {
    const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    applyTheme(next);
    try { localStorage.setItem(THEME_KEY, next); } catch (e) { /* ignore */ }
  });

  const normText = s => String(s || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');

  // alergény z meta textu (čísla 1–14): "[ 1, 7, 9 ]", "(1,3,7)", "A: 1,7", "· 1,3,7"
  function allergensOf(dish) {
    const s = String(dish.meta || '') + ' ' + String(dish.name || '') + (dish.allergens ? ' [' + dish.allergens + ']' : '');
    let m = s.match(/[\[\(]\s*(\d[\d\s,]*)\s*[\]\)]/);
    if (!m) m = s.match(/(?:A:|Al\.?)\s*:?\s*([\d,\s]+)/i);
    if (!m) m = s.match(/·\s*(\d+(?:[, ]\d+)*)\s*$/);
    if (!m) return null;
    return m[1].split(/[,\s]+/).filter(Boolean).map(Number).filter(n => n >= 1 && n <= 14);
  }
  const MEAT_RE = /(kurac|bravc|hovad|maso|rezen|gulas|svieck|steak|burger|losos|tuniak|sunka|slanina|klobas|parky|salama|pstruh|kacka|morcac|jahniac|divina|tokan|perkelt|segedin|plnka|kreveta|kalmar|prosciutto|salami|bacon|chicken|beef|pork|fish)/;
  const VEG_RE = /(syr|mozzarella|parmezan|tofu|zelenin|salat|spaget|cestovin|pizza|palacink|halusk|hrib|hliv|hub|fazul|sosovic|cocka|rizoto|quiche|gnocchi|lasagn|kapustnic|bryndz|korbac|tvaroh|vajc|omelet|frittat|wok)/;
  const isVeg = d => { const s = normText(d.name); return VEG_RE.test(s) && !MEAT_RE.test(s); };
  const isSalad = d => normText(d.name).includes('salat');
  // otváracie hodiny: "Po–Pi 11:00–15:00; So 9:00–17:00; Ne 9:00–17:00" → map[deň 0=Ne..6=So] = [[od,do],…]
  const hoursCache = new Map();
  const DAY_SEQ = [1, 2, 3, 4, 5, 6, 0]; // Po .. Ne
  function normDay(s) {
    return ({ po: 1, mo: 1, ut: 2, tu: 2, st: 3, we: 3, 'št': 4, th: 4, pi: 5, fr: 5, so: 6, sa: 6, ne: 0, su: 0 })[String(s || '').toLowerCase()];
  }
  function parseHours(h) {
    const key = String(h || '');
    if (hoursCache.has(key)) return hoursCache.get(key);
    const map = Array.from({ length: 7 }, () => []);
    let any = false;
    key.split(';').forEach(seg => {
      seg = seg.trim();
      if (!seg) return;
      const dm = seg.match(/(?:^|[\s,])(Po|Ut|St|Št|Pi|So|Ne|Mo|Tu|We|Th|Fr|Sa|Su)(?:\s*[–—-]\s*(Po|Ut|St|Št|Pi|So|Ne|Mo|Tu|We|Th|Fr|Sa|Su))?/i);
      if (!dm) return;
      const a = normDay(dm[1]), b = dm[2] ? normDay(dm[2]) : a;
      let i = DAY_SEQ.indexOf(a); const j = DAY_SEQ.indexOf(b);
      if (i < 0 || j < 0) return;
      const days = [];
      while (true) { days.push(DAY_SEQ[i]); if (i === j) break; i = (i + 1) % 7; }
      const times = [...seg.matchAll(/(\d{1,2})[:.](\d{2})\s*[–—-]\s*(\d{1,2})[:.](\d{2})/g)];
      if (!times.length) return;
      any = true;
      times.forEach(t => {
        const s = (+t[1]) * 60 + (+t[2]), e = (+t[3]) * 60 + (+t[4]);
        days.forEach(di => map[di].push([s, e]));
      });
    });
    const res = any ? map : null;
    hoursCache.set(key, res);
    return res;
  }
  function isOpenNow(r) {
    const map = parseHours(r.hours);
    if (!map) return false;
    const nd = new Date();
    const mins = nd.getHours() * 60 + nd.getMinutes();
    return (map[nd.getDay()] || []).some(([s, e]) => e > s ? (mins >= s && mins < e) : (mins >= s || mins < e));
  }
  function openSunday(r) {
    const map = parseHours(r.hours);
    return !!(map && map[0] && map[0].length);
  }
  function dayDishes(r, iso) {
    const day = r.days && r.days[iso];
    if (!day) return [];
    return (day.groups || []).reduce((a, g) => a.concat(g.dishes || []), []);
  }

  const FAV_KEY = 'obedy-kosice-favs';
  let favs = new Set();
  try { favs = new Set(JSON.parse(localStorage.getItem(FAV_KEY) || '[]')); } catch (e) { favs = new Set(); }
  function saveFavs() {
    try { localStorage.setItem(FAV_KEY, JSON.stringify([...favs])); } catch (e) { /* ignore */ }
  }

  function priceVal(s) {
    const m = String(s || '').match(/(\d[\d.,]*)\s?€/);
    if (!m) return null;
    const v = parseFloat(m[1].replace(',', '.'));
    return isNaN(v) ? null : v;
  }

  function minPrice(r, iso) {
    const day = r.days && r.days[iso];
    if (!day) return null;
    let best = null;
    (day.groups || []).forEach(g => (g.dishes || []).forEach(x => {
      const v = priceVal(x.price);
      if (v !== null && v > 0) best = best === null ? v : Math.min(best, v);
    }));
    return best;
  }

  const SOUP_RE = /polievk|\bsoup\b|vyvar|bujon|kyselic|kapustnic|hrstkov|drzkov|fazulov|sosovic|minestrone|borsc|zapraz|na kyslo|hraskov|paradajkov|hubov|\bkrem\b|zeleninov\w*\s*(\(|$)/i;
  const VOLUME_RE = /\b\d{2,3}\s?ml\b|\b0[,.]\d+\s?l\b/i;
  const soupGroup = g => SOUP_RE.test(deaccent(String(g.title || '')));
  const soupDish = d => {
    const s = deaccent(String(d.name || '') + ' ' + String(d.meta || ''));
    return SOUP_RE.test(s) || VOLUME_RE.test(s);
  };
  // najlacnejšie hlavné jedlo (polievky sa do „najlacnejšie" nepočítajú)
  function minMainPrice(r, iso) {
    const day = r.days && r.days[iso];
    if (!day) return null;
    let best = null;
    (day.groups || []).forEach(g => {
      if (soupGroup(g)) return;
      (g.dishes || []).forEach(x => {
        if (soupDish(x)) return;
        const v = priceVal(x.price);
        if (v !== null && v > 0) best = best === null ? v : Math.min(best, v);
      });
    });
    return best;
  }

  let eligible = [];
  let rollTimer = null;
  let rollStopTimer = null;
  let rollRevealTimer = null;

  const $ = s => document.querySelector(s);
  const daybar = $('#daybar'), list = $('#list'), empty = $('#empty'),
    modeEl = $('#mode'), randomBtn = $('#randomBtn'), overlay = $('#picker'),
    rollEl = $('#pickerRoll'), resultEl = $('#pickerResult'), pickerTitle = $('#pickerTitle'),
    pickerAddress = $('#pickerAddress'), pickerContact = $('#pickerContact'),
    pickerMenu = $('#pickerMenu'), pickerMap = $('#pickerMap'),
    pickerHint = $('#pickerHint'),
    priceSel = $('#priceSel'), searchInput = $('#searchInput'),
    statCount = $('#statCount'), statNear = $('#statNear'), statPrice = $('#statPrice'),
    citySel = $('#citySel'), dietChips = $('#dietChips'), allergenSel = $('#allergenSel'),
    filtersClear = $('#filtersClear'),
    locInput = $('#locInput'), locClear = $('#locClear'), locGeo = $('#locGeo'), h1when = $('#h1when'),
    againBtn = $('#againBtn'), pickerShare = $('#pickerShare'), closeBtn = $('#closeBtn'),
    rollFab = $('#rollFab'), rollAnim = $('#rollAnim'), pickerStats = $('#pickerStats'), rollSub = $('#rollSub'),
    pickerPicked = document.querySelector('.picker-picked');

  // mesto (Košice / Prešov / Žilina / Bratislava)
  $('#kickerCity').textContent = CITY_NAME;
  document.title = 'Roll for Lunch – Kam dnes na obed? · ' + CITY_NAME;
  citySel.value = CITY_KEY;
  citySel.addEventListener('change', () => {
    const k = citySel.value;
    try { localStorage.setItem('obedy-kosice-city', k); } catch (e) { /* ignore */ }
    location.href = location.pathname + (k === 'kosice' ? '' : '?mesto=' + k);
  });

  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
  ));

  function dishHTML(dish) {
    const allergens = dish.allergens || '';
    const metaBits = [dish.weight, dish.meta].filter(Boolean).join(' · ');
    return `<li class="dish">
      <div class="dish-row">
        <span class="dish-name">${esc(dish.name)}</span>
        ${dish.price ? '<span class="dish-fill"></span><span class="dish-price">' + esc(dish.price) + '</span>' : ''}
      </div>
      ${dish.desc ? `<span class="dish-desc">${esc(dish.desc)}</span>` : ''}
      ${(metaBits || allergens) ? `<span class="dish-meta">${esc(metaBits)}${metaBits && allergens ? ' · ' : ''}${allergens ? `<span class="allergens" title="Alergény: 1 lepok · 3 vajcia · 4 ryby · 7 mlieko · 8 orechy">A: ${esc(allergens)}</span>` : ''}</span>` : ''}
    </li>`;
  }

  const isJunkDish = d => {
    const n = String(d.name || '').trim();
    if (n.replace(/[\s.·…\-–—,;:()]/g, '').length < 2) return true;
    if (/www\.|https?:\/\/|prajeme|dobrú chuť|zistiť viac|newsletter|cookies/i.test(n)) return true;
    return n.length > 160;
  };
  function groupsHTML(day, opts) {
    opts = opts || {};
    let budget = (opts.limit && !opts.expanded) ? opts.limit : Infinity;
    let hiddenCount = 0, total = 0;
    const out = [];
    (day.groups || []).forEach(g => {
      let dishes = (g.dishes || []).filter(d => !isJunkDish(d));
      if (!dishes.length) return;
      total += dishes.length;
      if (budget <= 0) { hiddenCount += dishes.length; return; }
      if (dishes.length > budget) { hiddenCount += dishes.length - budget; dishes = dishes.slice(0, budget); }
      budget -= dishes.length;
      out.push(`
      <div class="group">
        ${g.title ? `<p class="group-title">${esc(g.title)}</p>` : ''}
        <ul class="dishes">${dishes.map(dishHTML).join('')}</ul>
      </div>`);
    });
    let html = `<div class="groups">${out.join('')}</div>`;
    if (opts.rid && opts.limit && total > opts.limit) {
      html += opts.expanded
        ? `<button type="button" class="more-btn" data-less="${esc(opts.rid)}">Zbaliť menu</button>`
        : `<button type="button" class="more-btn" data-more="${esc(opts.rid)}">Zobraziť celé menu (${total})</button>`;
    }
    return html;
  }

  function mapsUrl(r) {
    const addr = String(r.address || '');
    const city = CITY_NAME || 'Košice';
    const hasCity = addr.toLowerCase().includes(city.toLowerCase());
    const q = [r.name, addr, hasCity ? '' : city].filter(Boolean).join(', ');
    return 'https://www.google.com/maps/search/?api=1&query=' + encodeURIComponent(q);
  }

  function distLabel(r) {
    const km = distOf(r);
    if (km === null) return '';
    return String(km.toFixed(1)).replace('.', ',') + ' km' + (origin ? '' : ' od centra');
  }

  const phoneHref = p => String(p || '').replace(/[^\d+]/g, '');
  const CLOCK_SVG = '<svg class="ico" viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"></circle><path d="M12 7v5l3 2"></path></svg>';
  const PHONE_SVG = '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8.1 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2z"></path></svg>';

  function hueOf(s) { let h = 0; for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) % 360; return h; }
  function initialsOf(name) {
    const w = String(name).replace(/[^\p{L}\p{N}\s]/gu, ' ').split(/\s+/).filter(Boolean);
    return ((w[0] ? w[0][0] : '?') + (w[1] ? w[1][0] : '')).toUpperCase();
  }

  function dateShort(iso) {
    const dt = d(iso);
    return `${DAY_SHORT[dt.getDay()]} ${dt.getDate()}. ${dt.getMonth() + 1}.`;
  }

  const WEEKDAY_ACC = ['v nedeľu', 'v pondelok', 'v utorok', 'v stredu', 'vo štvrtok', 'v piatok', 'v sobotu'];
  const MONTH_GEN = ['januára', 'februára', 'marca', 'apríla', 'mája', 'júna', 'júla', 'augusta', 'septembra', 'októbra', 'novembra', 'decembra'];
  function dayWhen(iso) {
    if (iso === TODAY) return 'dnes';
    if (iso === TOMORROW) return 'zajtra';
    const dt = d(iso);
    return `${WEEKDAY_ACC[dt.getDay()]} ${dt.getDate()}. ${MONTH_GEN[dt.getMonth()]}`;
  }
  const capFirst = s => (s ? s[0].toUpperCase() + s.slice(1) : s);

  // dlhší nadpis (dátum) sa zalomí na 2 riadky – nič sa nezmenšuje na 1 riadok
  function fitTitle() {
    const el = document.querySelector('.hero h1');
    if (!el) return;
    // nadpis sa nezmenšuje na jeden riadok – dlhší dátum sa zalomí na 2 riadky, len mierne zmenší písmo
    el.classList.toggle('long', el.textContent.trim().length > 26);
  }
  window.addEventListener('resize', () => requestAnimationFrame(() => { fitTitle(); syncChipFade(); }));
  let resizeRelayoutTimer = null;
  window.addEventListener('resize', () => {
    clearTimeout(resizeRelayoutTimer);
    resizeRelayoutTimer = setTimeout(() => { if (REST.length) render(); }, 200);
  });
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(fitTitle);

  function chipLabel(iso) {
    if (iso === TODAY) return 'Dnes · ' + dateShort(iso);
    if (iso === TOMORROW) return 'Zajtra · ' + dateShort(iso);
    return dateShort(iso);
  }

  const addDaysIso = (iso, n) => {
    const t = d(iso);
    const x = new Date(t.getFullYear(), t.getMonth(), t.getDate() + n);
    return `${x.getFullYear()}-${pad(x.getMonth() + 1)}-${pad(x.getDate())}`;
  };

  function renderDaybar() {
    daybar.innerHTML = '';
    // vždy 8 dní od dneška (aj bez menu – dá sa preklikávať) + akékoľvek ďalšie dni s menu za tým
    const shown = [];
    for (let i = 0; i < 8; i++) shown.push(addDaysIso(TODAY, i));
    DATES.filter(iso => iso > shown[shown.length - 1]).forEach(iso => shown.push(iso));
    if (state.date < TODAY && !shown.includes(state.date)) shown.unshift(state.date);
    shown.forEach(iso => {
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = chipLabel(iso);
      if (iso === state.date) b.classList.add('active');
      b.setAttribute('aria-pressed', String(iso === state.date));
      if (iso < TODAY) b.classList.add('past');
      if (!DATES.includes(iso)) { b.classList.add('no-menu'); b.title = 'Na tento deň zatiaľ nie je zverejnené menu'; }
      b.addEventListener('click', () => { animateNext = true; state.date = iso; render(); });
      daybar.appendChild(b);
    });
  }

  function layoutCards(cards) {
    const gap = 16;
    const w = list.clientWidth || window.innerWidth;
    let n = window.innerWidth <= 760 ? 1 : Math.max(1, Math.floor((w + gap) / (330 + gap)));
    n = Math.min(n, 3, Math.max(1, cards.length));
    list.innerHTML = '';
    const cols = [], heights = [];
    for (let i = 0; i < n; i++) {
      const col = document.createElement('div');
      col.className = 'mcol';
      list.appendChild(col);
      cols.push(col);
      heights.push(0);
    }
    cards.forEach(c => {
      let idx = 0;
      for (let i = 1; i < n; i++) if (heights[i] < heights[idx]) idx = i;
      cols[idx].appendChild(c);
      heights[idx] += c.getBoundingClientRect().height + gap;
    });
  }

  let announceTimer = null;
  function syncUrl() {
    try {
      const p = new URLSearchParams(location.search);
      const set = (k, v) => { if (v === null || v === undefined || v === '' || v === false) p.delete(k); else p.set(k, String(v)); };
      if (state.date && state.date !== TODAY) p.set('den', state.date); else p.delete('den');
      p.delete('d');
      set('mode', state.mode === 'fav' ? 'fav' : '');
      set('cena', state.maxPrice ? state.maxPrice : '');
      set('veg', state.veg ? '1' : '');
      set('salad', state.salad ? '1' : '');
      set('sun', state.sun ? '1' : '');
      set('open', state.openNow ? '1' : '');
      set('alergen', state.allergen || '');
      set('q', state.query || '');
      p.delete('roll');
      const qs = p.toString();
      history.replaceState(null, '', location.pathname + (qs ? '?' + qs : '') + location.hash);
    } catch (e) { /* file:// alebo starý prehliadač */ }
  }

  function render() {
    renderDaybar();
    syncFilterUI();
    syncChipFade();
    h1when.textContent = dayWhen(state.date);
    fitTitle();
    // hláška pri starom dni (napr. mesto zatiaľ nemá zverejnené menu na dnes/ďalšie dni)
    let oldNotice = document.getElementById('oldNotice');
    if (state.date < TODAY) {
      if (!oldNotice) {
        oldNotice = document.createElement('p');
        oldNotice.id = 'oldNotice';
        oldNotice.className = 'notice';
        list.parentNode.insertBefore(oldNotice, list);
      }
      oldNotice.textContent = `Pre ${CITY_NAME} zatiaľ nie sú zverejnené menu na dnes ani na ďalšie dni — zobrazujeme posledné dostupné menu (${dateShort(state.date)}).`;
    } else if (oldNotice) {
      oldNotice.remove();
    }
    list.classList.toggle('anim', animateNext);
    animateNext = false;
    eligible = REST.filter(r => hasMenu(r, state.date))
      .filter(r => state.mode !== 'fav' || favs.has(r.id))
      .filter(r => {
        if (!state.maxPrice) return true;
        const p = minMainPrice(r, state.date);
        return p !== null && p <= state.maxPrice;
      })
      .filter(r => {
        const q = normText(state.query).trim();
        if (!q) return true;
        if (normText(r.name).includes(q) || normText(r.address).includes(q)) return true;
        return dayDishes(r, state.date).some(d => normText(d.name).includes(q));
      })
      .filter(r => !state.veg || dayDishes(r, state.date).some(isVeg))
      .filter(r => !state.salad || dayDishes(r, state.date).some(isSalad))
      .filter(r => !state.sun || openSunday(r))
      .filter(r => !state.openNow || isOpenNow(r))
      .filter(r => {
        if (!state.allergen) return true;
        const want = Number(state.allergen);
        return dayDishes(r, state.date).some(d => {
          const a = allergensOf(d);
          return a && a.length && !a.includes(want);
        });
      });
    eligible.sort((a, b) => {
      const da = distOf(a), db = distOf(b);
      return (da === null ? 999 : da) - (db === null ? 999 : db) || a.name.localeCompare(b.name, 'sk');
    });
    randomBtn.disabled = eligible.length === 0;
    rollFab.disabled = eligible.length === 0;
    const isFiltered = state.mode === 'fav' || state.maxPrice || state.query || state.veg || state.salad || state.sun || state.openNow || state.allergen;
    if (eligible.length) {
      if (isFiltered) {
        rollSub.innerHTML = eligible.length === 1
          ? 'Nevieš, čo na obed? Vo výbere máš jedno miesto — vyberiem ti ho.'
          : `Nevieš, čo na obed? Vo výbere máš <b>${eligible.length}</b> ${eligible.length < 5 ? 'miesta' : 'miest'} — jedno ti vyberiem.`;
      } else if (eligible.length === 1) {
        rollSub.innerHTML = `Nevieš, čo na obed? ${capFirst(dayWhen(state.date))} má menu len jedno miesto — vyberiem ti ho.`;
      } else {
        rollSub.innerHTML = `Nevieš, čo na obed? ${capFirst(dayWhen(state.date))} má menu <b>${eligible.length}</b> ${eligible.length < 5 ? 'miesta' : 'miest'} — jedno ti vyberiem.`;
      }
    } else {
      rollSub.innerHTML = isFiltered
        ? 'Pri týchto filtroch nič nemáme — uprav filtre alebo skús iný deň.'
        : `${capFirst(dayWhen(state.date))} zatiaľ nie je z čoho vyberať — skús iný deň.`;
    }
    document.title = `Roll for Lunch – Kam ${dayWhen(state.date)} na obed? · ${CITY_NAME}`;

    statCount.textContent = String(eligible.length);
    const dists = eligible.map(distOf).filter(v => typeof v === 'number');
    statNear.textContent = dists.length ? Math.min(...dists).toFixed(1).replace('.', ',') + ' km' : '–';
    const prices = eligible.map(r => minMainPrice(r, state.date)).filter(v => v !== null && isFinite(v));
    statPrice.textContent = prices.length ? Math.min(...prices).toFixed(2).replace('.', ',') + ' €' : '–';

    list.innerHTML = '';
    empty.hidden = eligible.length > 0;
    if (!eligible.length) {
      const future = DATES.filter(iso => iso >= TODAY);
      const past = DATES.filter(iso => iso < TODAY);
      if (state.mode === 'fav') {
        empty.textContent = 'Zatiaľ nemáš žiadne obľúbené – klikni na ♥ na karte reštaurácie.';
      } else if (state.maxPrice || state.query || state.veg || state.salad || state.sun || state.openNow || state.allergen) {
        empty.textContent = 'Pri týchto filtroch nič nemáme. Zruš filtre ✕ alebo skús iný deň.';
      } else if (!future.length && past.length) {
        const last = past[past.length - 1];
        empty.innerHTML = `Pre ${esc(CITY_NAME)} zatiaľ nie sú zverejnené menu na dnes ani na ďalšie dni.<br>Naposledy publikované: <b>${esc(dateShort(last))}</b> · <button type="button" class="link-btn" id="showOldBtn">Zobraziť staršie menu</button>`;
        const oldBtn = empty.querySelector('#showOldBtn');
        if (oldBtn) oldBtn.addEventListener('click', () => { animateNext = true; state.date = last; render(); });
      } else if (!future.length) {
        empty.textContent = `Pre ${esc(CITY_NAME)} zatiaľ nie sú zverejnené žiadne menu. Skús to znova neskôr.`;
      } else {
        empty.textContent = 'Na tento deň zatiaľ nemáme žiadne menu. Skús iný deň vyššie.';
      }
    }

    const cardEls = [];
    eligible.forEach((r, idx) => {
      const day = r.days[state.date];
      const isFav = favs.has(r.id);
      const card = document.createElement('article');
      card.className = 'card';
      card.dataset.rid = r.id;
      card.innerHTML = `
        <div class="card-head">
          <span class="avatar" aria-hidden="true" style="--h:${hueOf(r.name)}">${esc(initialsOf(r.name))}</span>
          <div class="titles">
            <h3>${esc(r.name)}</h3>
            ${r.address ? `<p class="address">${esc(r.address)}${distLabel(r) ? ` · <span class="dist">${esc(distLabel(r))}</span>` : ''}</p>` : ''}
            ${r.weekly ? `<div class="badges"><span class="week-badge">Týždenné menu</span></div>` : ''}
          </div>
          <button type="button" class="fav${isFav ? ' on' : ''}" data-fav="${esc(r.id)}" aria-pressed="${isFav}" title="${isFav ? 'Odobrať z obľúbených' : 'Pridať medzi obľúbené'}">♥</button>
        </div>
        ${groupsHTML(day, { limit: 5, expanded: expandedCards.has(r.id), rid: r.id })}
        <div class="card-foot">
          ${r.hours ? `<p class="hours">${CLOCK_SVG}<span>${esc(r.hours)}</span></p>` : ''}
          <div class="foot-row">
            <span class="day-hours">${esc(day.label || '')}${day.hours ? ' · ' + esc(day.hours) : ''}</span>
            <span class="foot-links">
              ${r.website ? `<a class="pill web" href="${esc(r.website)}" target="_blank" rel="noopener" title="Web reštaurácie">Web ↗</a>` : ''}
              ${r.phone ? `<a class="pill tel" href="tel:${phoneHref(r.phone)}" title="Zavolať a rezervovať">${PHONE_SVG}${esc(r.phone)}</a>` : ''}
              <a class="pill map" href="${esc(mapsUrl(r))}" target="_blank" rel="noopener">Mapa ↗</a>
              <button type="button" class="pill share-btn" data-share="${esc(r.id)}" title="Zdieľať toto menu">Zdieľať</button>
            </span>
          </div>
        </div>`;
      cardEls.push(card);
    });

    layoutCards(cardEls);

    // aria-live: čítačke ohlásime len počet výsledkov (nie celý zoznam)
    clearTimeout(announceTimer);
    announceTimer = setTimeout(() => {
      const el = document.getElementById('liveStatus');
      if (el) el.textContent = eligible.length === 0
        ? 'Žiadne výsledky'
        : (eligible.length === 1 ? '1 reštaurácia' : eligible.length < 5 ? eligible.length + ' reštaurácie' : eligible.length + ' reštaurácií');
    }, 400);

    syncUrl();

    if (pendingHighlight) {
      const el = list.querySelector(`[data-rid="${(window.CSS && CSS.escape) ? CSS.escape(pendingHighlight) : pendingHighlight}"]`);
      if (el) {
        el.classList.add('flash');
        setTimeout(() => el.scrollIntoView({ behavior: 'smooth', block: 'center' }), 80);
      }
      pendingHighlight = '';
    }
  }

  /* ---------- modály: scroll-lock + focus-trap ---------- */
  let lockCount = 0;
  function lockScroll(on) {
    lockCount = Math.max(0, lockCount + (on ? 1 : -1));
    const hide = lockCount > 0;
    document.documentElement.style.overflow = hide ? 'hidden' : '';
    document.body.style.overflow = hide ? 'hidden' : '';
  }
  const FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';
  function trapTab(e, root) {
    const f = [...root.querySelectorAll(FOCUSABLE)].filter(x => x.offsetParent !== null);
    if (!f.length) return;
    const first = f[0], last = f[f.length - 1];
    if (e.shiftKey && (document.activeElement === first || !root.contains(document.activeElement))) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }
  function focusModal(root) {
    const card = root.querySelector('.picker-card');
    if (!card) return;
    if (!card.hasAttribute('tabindex')) card.setAttribute('tabindex', '-1');
    try { card.focus({ preventScroll: true }); } catch (e) { /* ignore */ }
  }

  /* ---------- random picker (Roll) ---------- */

  const ROLL_KEY = 'obedy-kosice-rolls';
  let rollStats = (() => {
    try {
      const o = JSON.parse(localStorage.getItem(ROLL_KEY) || 'null');
      if (o && typeof o.total === 'number' && Array.isArray(o.days)) return o;
    } catch (e) { /* ignore */ }
    return { total: 0, days: [] };
  })();
  function saveRollStats() {
    try { localStorage.setItem(ROLL_KEY, JSON.stringify({ total: rollStats.total, days: rollStats.days.slice(-120) })); } catch (e) { /* ignore */ }
  }
  function isoOf(dt) { return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}`; }
  function rollStreak() {
    const set = new Set(rollStats.days);
    const d = new Date(TODAY + 'T12:00:00');
    if (!set.has(isoOf(d))) d.setDate(d.getDate() - 1);
    let n = 0;
    while (set.has(isoOf(d))) { n++; d.setDate(d.getDate() - 1); }
    return n;
  }
  function buzz(ms) { try { if (navigator.vibrate) navigator.vibrate(ms); } catch (e) { /* ignore */ } }
  function setRolling(on) {
    randomBtn.classList.toggle('rolling', on);
    rollFab.classList.toggle('rolling', on);
    rollAnim.hidden = !on;
  }

  function clearTimers() {
    clearInterval(rollTimer); rollTimer = null;
    clearTimeout(rollStopTimer); rollStopTimer = null;
    clearTimeout(rollRevealTimer); rollRevealTimer = null;
  }

  const REDUCE_MOTION = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  let lastWinnerId = null;
  function startRoll() {
    if (!eligible.length) return;
    clearTimers();
    resultEl.hidden = true;
    rollEl.hidden = false;
    // anti-repeat: ak je >1 možnosť, nepadne tá istá ako predtým
    const pool = (eligible.length > 1 && lastWinnerId) ? eligible.filter(x => x.id !== lastWinnerId) : eligible;
    const winner = pool[Math.floor(Math.random() * pool.length)];
    if (REDUCE_MOTION) {
      rollEl.textContent = winner.name;
      setRolling(false);
      rollRevealTimer = setTimeout(() => showWinner(winner), 250);
      return;
    }
    setRolling(true);
    buzz(25);
    let i = (eligible.indexOf(winner) + 1) % eligible.length;
    const DURATION = 1100;

    const tick = () => {
      rollEl.textContent = eligible[i].name;
      i = (i + 1) % eligible.length;
    };
    tick();
    rollTimer = setInterval(tick, 70);
    rollStopTimer = setTimeout(() => {
      clearInterval(rollTimer); rollTimer = null;
      rollEl.textContent = winner.name;
      rollRevealTimer = setTimeout(() => showWinner(winner), 200);
    }, DURATION);
  }

  function openPicker() {
    if (!eligible.length) return;
    if (overlay.hidden) { overlayReturnFocus = document.activeElement; lockScroll(true); }
    overlay.hidden = false;
    pickerHint.hidden = false;
    pickerHint.textContent = eligible.length === 1
      ? 'Na tento deň máme zatiaľ menu len od jednej reštaurácie.'
      : `Na výber je ${eligible.length} reštaurácií s menu.`;
    pickerStats.hidden = true;
    startRoll();
    setTimeout(() => focusModal(overlay), 30);
  }

  let currentWinner = null, overlayReturnFocus = null;

  function showWinner(r) {
    const day = r.days[state.date];
    currentWinner = r;
    lastWinnerId = r.id;
    setRolling(false);
    buzz(35);
    rollEl.hidden = true;
    resultEl.hidden = false;
    pickerPicked.textContent = state.date === TODAY ? 'Dnes ti padlo…' : (state.date === TOMORROW ? 'Zajtra ti padlo…' : 'Vybral som ti…');
    pickerTitle.textContent = r.name;
    pickerAddress.textContent = [r.address, distLabel(r), r.weekly ? 'Týždenné menu' : ''].filter(Boolean).join(' · ');
    const contactBits = [];
    if (r.phone) contactBits.push(`<a href="tel:${phoneHref(r.phone)}">${esc(r.phone)}</a>`);
    if (r.email) contactBits.push(`<a href="mailto:${esc(r.email)}">${esc(r.email)}</a>`);
    if (r.website) {
      const pretty = String(r.website).replace(/^https?:\/\//, '').replace(/\/$/, '');
      contactBits.push(`<a href="${esc(r.website)}" target="_blank" rel="noopener">${esc(pretty)} ↗</a>`);
    }
    pickerContact.innerHTML = contactBits.join('<span class="dot">·</span>');
    pickerContact.hidden = contactBits.length === 0;
    pickerMenu.innerHTML = groupsHTML(day);
    pickerMap.href = mapsUrl(r);
    rollStats.total += 1;
    if (!rollStats.days.includes(TODAY)) rollStats.days.push(TODAY);
    saveRollStats();
    const streak = rollStreak();
    const bits = [`Tvoj roll vybral už ${rollStats.total}×`];
    if (streak >= 2) bits.push(`${streak} ${streak < 5 ? 'dni' : 'dní'} po sebe si nechal rozhodnúť`);
    pickerStats.textContent = bits.join(' · ');
    pickerStats.hidden = false;
  }

  function closePicker() {
    if (overlay.hidden) return;
    clearTimers();
    setRolling(false);
    rollEl.hidden = false;
    resultEl.hidden = true;
    overlay.hidden = true;
    lockScroll(false);
    if (overlayReturnFocus && overlayReturnFocus.focus) {
      try { overlayReturnFocus.focus({ preventScroll: true }); } catch (e) { /* ignore */ }
    }
  }

  randomBtn.addEventListener('click', openPicker);
  rollFab.addEventListener('click', openPicker);
  againBtn.addEventListener('click', startRoll);
  pickerShare.addEventListener('click', () => { if (currentWinner) shareRestaurant(currentWinner, true); });
  closeBtn.addEventListener('click', closePicker);
  overlay.addEventListener('click', e => { if (e.target === overlay) closePicker(); });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !overlay.hidden) closePicker();
  });
  document.addEventListener('keydown', e => {
    if (e.key !== 'Tab') return;
    if (!overlay.hidden) trapTab(e, overlay);
    else if (shareOverlay && !shareOverlay.hidden) trapTab(e, shareOverlay);
  });
  // klávesnica: R = hoď kockou
  document.addEventListener('keydown', e => {
    if ((e.key || '').toLowerCase() !== 'r' || e.metaKey || e.ctrlKey || e.altKey) return;
    const t = e.target, tag = t && t.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (t && t.isContentEditable)) return;
    if (!overlay.hidden || !shareOverlay.hidden) return;
    e.preventDefault();
    openPicker();
  });

  modeEl.addEventListener('click', e => {
    const btn = e.target.closest('button[data-mode]');
    if (!btn) return;
    state.mode = btn.dataset.mode;
    [...modeEl.querySelectorAll('button')].forEach(b => b.classList.toggle('active', b === btn));
    render();
  });

  priceSel.addEventListener('change', () => {
    state.maxPrice = priceSel.value ? parseFloat(priceSel.value) : null;
    render();
  });

  searchInput.addEventListener('input', () => {
    state.query = searchInput.value || '';
    render();
  });

  const chipKey = b => b.dataset.open ? 'openNow' : b.dataset.veg ? 'veg' : b.dataset.salad ? 'salad' : 'sun';
  function syncChipFade() {
    if (!dietChips) return;
    dietChips.classList.toggle('scrollable', dietChips.scrollWidth > dietChips.clientWidth + 2);
  }
  dietChips.addEventListener('click', e => {
    const btn = e.target.closest('button[data-open],button[data-veg],button[data-salad],button[data-sun]');
    if (!btn) return;
    const key = chipKey(btn);
    state[key] = !state[key];
    render();
  });

  allergenSel.addEventListener('change', () => {
    state.allergen = allergenSel.value || '';
    render();
  });

  // --- filtre (inline chipy – aktívne vidno priamo na lište a výsledky sa menia naživo) ---
  function syncFilterUI() {
    [...dietChips.querySelectorAll('button')].forEach(b => {
      const on = !!state[chipKey(b)];
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', String(on));
    });
    [...modeEl.querySelectorAll('button')].forEach(b => b.classList.toggle('active', b.dataset.mode === state.mode));
    allergenSel.value = state.allergen || '';
    priceSel.value = state.maxPrice ? String(state.maxPrice) : '';
    filtersClear.hidden = !(state.veg || state.salad || state.sun || state.openNow || state.allergen || state.maxPrice || state.query);
  }
  filtersClear.addEventListener('click', () => {
    state.veg = state.salad = state.sun = state.openNow = false;
    state.allergen = '';
    state.maxPrice = null;
    state.query = '';
    searchInput.value = '';
    render();
  });

  // --- poloha firmy (autocomplete cez Nominatim) -------------------------
  const locList = $('#locList');
  let locResults = [], locTimer = null, locActive = -1;
  function saveOrigin() {
    try {
      if (origin) localStorage.setItem(LOC_KEY, JSON.stringify(origin));
      else localStorage.removeItem(LOC_KEY);
    } catch (e) { /* ignore */ }
  }
  function syncLocUI() {
    locClear.hidden = !origin;
    locInput.value = origin && origin.label ? origin.label : '';
  }
  function hideLocList() {
    locList.hidden = true;
    locList.innerHTML = '';
    locResults = [];
    locActive = -1;
  }
  function placeLabel(p) {
    const street = [p.street, p.housenumber].filter(Boolean).join(' ');
    const name = p.name || '';
    const city = p.city || p.town || p.village || p.municipality || '';
    let line1 = street || name;
    if (name && street && name !== street) line1 = name + ', ' + street;
    return [line1, city].filter(Boolean).join(', ') || 'Košice';
  }
  const deaccent = s => String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '');
  function cityViewbox() {
    const c = DATA.center;
    if (!c || typeof c.lat !== 'number') return '';
    return [c.lon - 0.14, c.lat - 0.085, c.lon + 0.14, c.lat + 0.085].join(',');
  }
  function fromPhoton(f) {
    const p = f.properties || {};
    const c = (f.geometry && f.geometry.coordinates) || [];
    return {
      name: p.name || '', street: p.street || '', housenumber: p.housenumber || '',
      city: p.city || p.town || p.village || '', lat: c[1], lon: c[0],
    };
  }
  function fromNominatim(j) {
    const a = j.address || {};
    return {
      name: a.amenity || a.shop || a.tourism || a.building || '',
      street: a.road || a.pedestrian || a.footway || '', housenumber: a.house_number || '',
      city: a.city || a.town || a.village || a.municipality || '',
      lat: parseFloat(j.lat), lon: parseFloat(j.lon),
    };
  }
  async function photonSearch(q) {
    let url = 'https://photon.komoot.io/api/?q=' + encodeURIComponent(q) + '&limit=10';
    if (DATA.center) url += '&lat=' + DATA.center.lat + '&lon=' + DATA.center.lon;
    const vb = cityViewbox();
    if (vb) url += '&bbox=' + vb;
    const res = await fetch(url);
    if (!res.ok) throw new Error('photon ' + res.status);
    const js = await res.json();
    return (js.features || []).map(fromPhoton);
  }
  async function nominatimSearch(q, bounded) {
    let url = 'https://nominatim.openstreetmap.org/search?format=jsonv2&addressdetails=1&limit=8&countrycodes=sk&q=' + encodeURIComponent(q);
    const vb = cityViewbox();
    if (bounded && vb) url += '&viewbox=' + vb + '&bounded=1';
    const res = await fetch(url);
    if (!res.ok) throw new Error('nominatim ' + res.status);
    const js = await res.json();
    return (Array.isArray(js) ? js : []).map(fromNominatim);
  }
  function renderLocList(msg) {
    locList.innerHTML = '';
    if (msg) {
      const d = document.createElement('div');
      d.className = 'loc-empty';
      d.textContent = msg;
      locList.appendChild(d);
      locList.hidden = false;
      return;
    }
    if (!locResults.length) { hideLocList(); return; }
    locResults.forEach((it, i) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'loc-item' + (i === locActive ? ' active' : '');
      b.setAttribute('role', 'option');
      b.textContent = it.label;
      b.addEventListener('mousedown', e => { e.preventDefault(); choosePlace(it); });
      locList.appendChild(b);
    });
    locList.hidden = false;
  }
  function choosePlace(it) {
    origin = { lat: it.lat, lon: it.lon, label: it.label };
    saveOrigin();
    hideLocList();
    syncLocUI();
    locInput.blur();
    render();
  }
  const locCache = {};
  function applyLocResults(results, q) {
    if (locInput.value.trim() !== q) return; // medzitým sa zmenil vstup
    locResults = results;
    renderLocList(results.length ? '' : 'Adresa sa nenašla – skús iný formát (ulica + číslo + mesto)');
  }
  async function searchPlaces(q) {
    renderLocList('Hľadám…');
    const qn = deaccent(q).replace(/\s+/g, ' ').trim();
    const cacheKey = CITY_KEY + '|' + qn.toLowerCase();
    if (locCache[cacheKey]) { applyLocResults(locCache[cacheKey], q); return; }
    let places = [];
    try { places = await photonSearch(qn); } catch (e) { places = []; }
    if (!places.length) { try { places = await nominatimSearch(qn, true); } catch (e) { places = []; } }
    if (!places.length) { try { places = await nominatimSearch(qn + ' ' + deaccent(CITY_NAME), false); } catch (e) { places = []; } }
    if (places.length) {
      const cn = normText(deaccent(CITY_NAME));
      const inCity = places.filter(p => {
        const s = normText(deaccent(p.city || ''));
        return s && (s === cn || s.startsWith(cn + '-') || s.startsWith(cn + ' '));
      });
      if (inCity.length) places = inCity;
      if (DATA.center) {
        places = places.slice().sort((a, b) =>
          kmBetween([DATA.center.lat, DATA.center.lon], [a.lat, a.lon]) -
          kmBetween([DATA.center.lat, DATA.center.lon], [b.lat, b.lon]));
      }
    }
    const seen = new Set();
    const out = [];
    places.forEach(p => {
      const label = placeLabel(p);
      if (!label || seen.has(label) || typeof p.lat !== 'number' || isNaN(p.lat)) return;
      seen.add(label);
      out.push({ lat: p.lat, lon: p.lon, label });
    });
    locCache[cacheKey] = out.slice(0, 6);
    applyLocResults(locCache[cacheKey], q);
  }
  locInput.addEventListener('input', () => {
    const q = locInput.value.trim();
    if (locTimer) clearTimeout(locTimer);
    if (q.length < 3) { hideLocList(); return; }
    locTimer = setTimeout(() => searchPlaces(q), 280);
  });
  locInput.addEventListener('focus', () => {
    if (origin && locInput.value === origin.label) locInput.select();
    if (locInput.value.trim().length >= 3 && locResults.length) { locActive = -1; renderLocList(); }
  });
  locInput.addEventListener('blur', () => {
    if (locTimer) { clearTimeout(locTimer); locTimer = null; }
    // ak nezvolil novú adresu, vráť pôvodnú (aby sa nemusel najprv mazať)
    setTimeout(() => {
      hideLocList();
      if (origin) { if (locInput.value.trim() !== origin.label) syncLocUI(); }
      else if (locInput.value.trim()) locInput.value = '';
    }, 160);
  });
  locInput.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown' && locResults.length) {
      e.preventDefault(); locActive = (locActive + 1) % locResults.length; renderLocList();
    } else if (e.key === 'ArrowUp' && locResults.length) {
      e.preventDefault(); locActive = (locActive - 1 + locResults.length) % locResults.length; renderLocList();
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (locResults.length) choosePlace(locResults[Math.max(0, locActive)]);
      else if (locInput.value.trim().length >= 3) { if (locTimer) clearTimeout(locTimer); searchPlaces(locInput.value.trim()); }
    } else if (e.key === 'Escape') {
      hideLocList();
      if (origin) syncLocUI();
    }
  });
  document.addEventListener('click', e => {
    if (!e.target.closest('.loc-wrap')) hideLocList();
  });
  locClear.addEventListener('click', e => {
    e.preventDefault(); e.stopPropagation();
    origin = null; saveOrigin(); locInput.value = ''; hideLocList(); syncLocUI(); render();
  });
  locGeo.addEventListener('click', e => {
    e.preventDefault(); e.stopPropagation();
    if (!navigator.geolocation) { renderLocList('Tento prehliadač nepodporuje zistenie polohy'); return; }
    renderLocList('Zisťujem polohu…');
    navigator.geolocation.getCurrentPosition(
      pos => {
        origin = { lat: pos.coords.latitude, lon: pos.coords.longitude, label: 'Moja poloha' };
        saveOrigin(); hideLocList(); syncLocUI(); render();
      },
      () => { renderLocList('Polohu sa nepodarilo zistiť – povoľ prístup k polohe v prehliadači'); },
      { enableHighAccuracy: false, timeout: 12000, maximumAge: 60000 }
    );
  });
  syncLocUI();

  // --- zdieľanie + QR ----------------------------------------------------
  const shareBtn = $('#shareBtn'), shareOverlay = $('#share'), qrBox = $('#qrBox'),
    shareUrlEl = $('#shareUrl'), shareCopy = $('#shareCopy'), shareNative = $('#shareNative'),
    shareClose = $('#shareClose'), shareTitleEl = $('#shareTitle'), shareTextEl = $('#shareText');
  let shareData = { title: 'Pošli kamošovi na obed', text: '', url: '' };
  const currentUrl = () => location.href.split('#')[0];
  let qrLibPromise = null;
  function loadQrLib() {
    if (window.qrcode) return Promise.resolve();
    if (!qrLibPromise) qrLibPromise = new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = 'qrcode.min.js';
      s.onload = resolve;
      s.onerror = () => { qrLibPromise = null; reject(new Error('qr')); };
      document.head.appendChild(s);
    });
    return qrLibPromise;
  }
  async function renderQr(url) {
    qrBox.innerHTML = '<span class="qr-loading">…</span>';
    try {
      await loadQrLib();
      const qr = qrcode(0, 'M'); qr.addData(url); qr.make();
      qrBox.innerHTML = qr.createSvgTag({ cellSize: 6, margin: 2, scalable: true });
    } catch (e) { qrBox.textContent = 'QR kód sa nepodarilo vygenerovať'; }
  }
  let shareReturnFocus = null;
  function closeShare() {
    if (shareOverlay.hidden) return;
    shareOverlay.hidden = true;
    lockScroll(false);
    if (shareReturnFocus && shareReturnFocus.focus) {
      try { shareReturnFocus.focus({ preventScroll: true }); } catch (e) { /* ignore */ }
    }
  }
  function openShare(data) {
    if (shareOverlay.hidden) { shareReturnFocus = document.activeElement; lockScroll(true); }
    shareData = Object.assign({ title: 'Pošli kamošovi na obed', text: '', url: currentUrl() }, data || {});
    shareTitleEl.textContent = shareData.title;
    shareTextEl.textContent = shareData.text;
    shareTextEl.hidden = !shareData.text;
    shareUrlEl.textContent = shareData.url;
    renderQr(shareData.url);
    shareNative.hidden = !navigator.share;
    shareCopy.textContent = shareData.text ? 'Kopírovať text' : 'Kopírovať odkaz';
    shareOverlay.hidden = false;
    setTimeout(() => focusModal(shareOverlay), 30);
  }
  shareBtn.addEventListener('click', () => openShare());
  shareClose.addEventListener('click', closeShare);
  shareOverlay.addEventListener('click', e => { if (e.target === shareOverlay) closeShare(); });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !shareOverlay.hidden) closeShare();
  });
  shareCopy.addEventListener('click', async () => {
    const payload = shareData.text ? shareData.text + '\n' + shareData.url : shareData.url;
    try {
      await navigator.clipboard.writeText(payload);
      shareCopy.textContent = 'Skopírované ✓';
      setTimeout(() => { shareCopy.textContent = shareData.text ? 'Kopírovať text' : 'Kopírovať odkaz'; }, 1600);
    } catch (e) { window.prompt('Skopíruj:', payload); }
  });
  shareNative.addEventListener('click', async () => {
    try { await navigator.share({ title: shareData.title, text: shareData.text || undefined, url: shareData.url }); }
    catch (e) { /* zrušené */ }
  });

  function dishSummary(day, limit) {
    const ds = [];
    ((day && day.groups) || []).forEach(g => (g.dishes || []).forEach(d => {
      if (d && d.name && d.name.replace(/[.\s·…\-–—,;:()]/g, '').length >= 2) ds.push(d.name + (d.price ? ' (' + d.price + ')' : ''));
    }));
    const shown = ds.slice(0, limit || 4);
    return shown.join(' · ') + (ds.length > shown.length ? ' …' : '');
  }
  function shareRestaurant(r, fromRandom) {
    const day = r.days[state.date] || {};
    const dstr = state.date === TODAY ? 'dnes' : state.date === TOMORROW ? 'zajtra' : dateShort(state.date);
    const whenCap = capFirst(dayWhen(state.date));
    const addr = r.address ? ' – ' + r.address : '';
    const lead = fromRandom
      ? `${whenCap} mi náhodný výber vybral: ${r.name}${addr}`
      : `${r.name}${addr}`;
    const text = `${lead}\nMenu ${dstr}: ${dishSummary(day, 4) || 'neuvedené'}`;
    const base = currentUrl();
    const sep = base.includes('?') ? '&' : '?';
    const url = base + sep + 'r=' + encodeURIComponent(r.id) + '&d=' + state.date;
    openShare({ title: fromRandom ? `${whenCap} mi padlo…` : r.name, text, url });
  }
  list.addEventListener('click', e => {
    const sb = e.target.closest('button[data-share]');
    if (!sb) return;
    const r = REST.find(x => x.id === sb.dataset.share);
    if (r) shareRestaurant(r, false);
  });

  list.addEventListener('click', e => {
    const btn = e.target.closest('button[data-fav]');
    if (!btn) return;
    const id = btn.dataset.fav;
    if (favs.has(id)) favs.delete(id); else favs.add(id);
    saveFavs();
    btn.classList.toggle('on', favs.has(id));
    btn.setAttribute('aria-pressed', String(favs.has(id)));
    btn.title = favs.has(id) ? 'Odobrať z obľúbených' : 'Pridať medzi obľúbené';
    if (state.mode === 'fav') render(); // v „Obľúbené" karta zmizne
  });

  if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => {
      navigator.serviceWorker.register('sw.js', { updateViaCache: 'none' })
        .catch(() => { /* file:// alebo offline */ });
    });
    // keď sa nasadí nový SW, stránka sa sama obnoví s čerstvou verziou
    let swRefreshing = false;
    navigator.serviceWorker.addEventListener('controllerchange', () => {
      if (swRefreshing) return;
      swRefreshing = true;
      window.location.reload();
    });
  }

  list.addEventListener('click', e => {
    const mb = e.target.closest('button[data-more],button[data-less]');
    if (!mb) return;
    const id = mb.dataset.more || mb.dataset.less;
    if (expandedCards.has(id)) expandedCards.delete(id); else expandedCards.add(id);
    render();
  });

  if (DATA.generated_at) {
    const gen = new Date(DATA.generated_at);
    $('#generated').textContent = 'Dáta stiahnuté: ' + gen.toLocaleString('sk-SK');
  }

  searchInput.value = state.query || '';
  render();
  if (wantRoll) setTimeout(() => { if (eligible.length && overlay.hidden) openPicker(); }, 350);
})();
