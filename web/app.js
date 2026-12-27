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
  const state = { date: TODAY, mode: 'all', maxPrice: null, query: '', veg: false, salad: false, sun: false, allergen: '' };

  // poloha firmy (voliteľná) – vzdialenosti sa počítajú od nej
  const LOC_KEY = 'obedy-kosice-origin';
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
  function applyTheme(t) {
    document.documentElement.dataset.theme = t;
    themeBtn.textContent = t === 'dark' ? '☀' : '☾';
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
    const s = String(dish.meta || '') + ' ' + String(dish.name || '');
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
  function openSunday(r) {
    const h = String(r.hours || '');
    if (!h) return false;
    if (!/(?:^|[^a-zA-Zá-ž])(Ne|Su)(?:[^a-zA-Zá-ž]|$)/.test(h)) return false;
    return !/Ne[^;]*zatvoren/i.test(h);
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
    priceChips = $('#priceChips'), searchInput = $('#searchInput'),
    statCount = $('#statCount'), statNear = $('#statNear'), statPrice = $('#statPrice'),
    citySel = $('#citySel'), dietChips = $('#dietChips'), allergenSel = $('#allergenSel'),
    locInput = $('#locInput'), locClear = $('#locClear'),
    againBtn = $('#againBtn'), closeBtn = $('#closeBtn');

  // mesto (Košice / Prešov / Žilina / Bratislava)
  $('#brandCity').textContent = CITY_NAME;
  $('#kickerCity').textContent = CITY_NAME;
  document.title = 'Obedy ' + CITY_NAME;
  citySel.value = CITY_KEY;
  citySel.addEventListener('change', () => {
    const k = citySel.value;
    location.href = location.pathname + (k === 'kosice' ? '' : '?mesto=' + k);
  });

  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
  ));

  function dishHTML(dish) {
    return `<li class="dish">
      <div class="dish-row">
        <span class="dish-name">${esc(dish.name)}</span>
        ${dish.price ? '<span class="dish-fill"></span><span class="dish-price">' + esc(dish.price) + '</span>' : ''}
      </div>
      ${dish.desc ? `<span class="dish-desc">${esc(dish.desc)}</span>` : ''}
      ${dish.meta ? `<span class="dish-meta">${esc(dish.meta)}</span>` : ''}
    </li>`;
  }

  function groupsHTML(day) {
    return `<div class="groups">` + (day.groups || []).map(g => `
      <div class="group">
        ${g.title ? `<p class="group-title">${esc(g.title)}</p>` : ''}
        <ul class="dishes">${(g.dishes || []).map(dishHTML).join('')}</ul>
      </div>`).join('') + `</div>`;
  }

  function mapsUrl(r) {
    const q = [r.name, r.address, 'Košice'].filter(Boolean).join(', ');
    return 'https://www.google.com/maps/search/?api=1&query=' + encodeURIComponent(q);
  }

  function distLabel(r) {
    const km = distOf(r);
    if (km === null) return '';
    return String(km.toFixed(1)).replace('.', ',') + ' km ' + (origin ? 'od firmy' : 'od centra');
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

  function chipLabel(iso) {
    const base = dateShort(iso);
    return iso === TODAY ? 'Dnes · ' + base : base;
  }

  function renderDaybar() {
    daybar.innerHTML = '';
    DATES.filter(iso => iso >= TODAY).forEach(iso => {
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = chipLabel(iso);
      if (iso === state.date) b.classList.add('active');
      b.addEventListener('click', () => { state.date = iso; render(); });
      daybar.appendChild(b);
    });
  }

  function render() {
    renderDaybar();
    eligible = REST.filter(r => hasMenu(r, state.date))
      .filter(r => state.mode !== 'fav' || favs.has(r.id))
      .filter(r => {
        if (!state.maxPrice) return true;
        const p = minPrice(r, state.date);
        return p !== null && p <= state.maxPrice;
      })
      .filter(r => { const q = normText(state.query).trim(); return !q || normText(r.name).includes(q); })
      .filter(r => !state.veg || dayDishes(r, state.date).some(isVeg))
      .filter(r => !state.salad || dayDishes(r, state.date).some(isSalad))
      .filter(r => !state.sun || openSunday(r))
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

    statCount.textContent = String(eligible.length);
    const dists = eligible.map(distOf).filter(v => typeof v === 'number');
    statNear.textContent = dists.length ? Math.min(...dists).toFixed(1).replace('.', ',') + ' km' : '–';
    const prices = eligible.map(r => minPrice(r, state.date)).filter(v => v !== null && isFinite(v));
    statPrice.textContent = prices.length ? Math.min(...prices).toFixed(2).replace('.', ',') + ' €' : '–';

    list.innerHTML = '';
    empty.hidden = eligible.length > 0;
    if (!eligible.length) {
      empty.textContent = state.mode === 'fav'
        ? 'Zatiaľ nemáš žiadne obľúbené – klikni na ♥ na karte reštaurácie.'
        : state.maxPrice
          ? 'V tejto cene dnes nič nemáme. Skús vyššiu cenu alebo iný deň.'
          : 'Na tento deň zatiaľ nemáme žiadne menu. Skús iný deň alebo prepni na „Všetky“.';
    }

    eligible.forEach((r, idx) => {
      const day = r.days[state.date];
      const isFav = favs.has(r.id);
      const card = document.createElement('article');
      card.className = 'card';
      card.style.animationDelay = Math.min(idx, 12) * 22 + 'ms';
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
        ${groupsHTML(day)}
        <div class="card-foot">
          ${r.hours ? `<p class="hours">${CLOCK_SVG}<span>${esc(r.hours)}</span></p>` : ''}
          <div class="foot-row">
            <span class="day-hours">${esc(day.label || '')}${day.hours ? ' · ' + esc(day.hours) : ''}</span>
            <span class="foot-links">
              ${r.phone ? `<a class="pill tel" href="tel:${phoneHref(r.phone)}" title="Zavolať a rezervovať">${PHONE_SVG}${esc(r.phone)}</a>` : ''}
              <a class="pill map" href="${esc(mapsUrl(r))}" target="_blank" rel="noopener">Mapa ↗</a>
            </span>
          </div>
        </div>`;
      list.appendChild(card);
    });
  }

  /* ---------- random picker ---------- */

  function clearTimers() {
    clearInterval(rollTimer); rollTimer = null;
    clearTimeout(rollStopTimer); rollStopTimer = null;
    clearTimeout(rollRevealTimer); rollRevealTimer = null;
  }

  function startRoll() {
    if (!eligible.length) return;
    clearTimers();
    resultEl.hidden = true;
    rollEl.hidden = false;
    const winner = eligible[Math.floor(Math.random() * eligible.length)];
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
    overlay.hidden = false;
    pickerHint.hidden = eligible.length !== 1;
    pickerHint.textContent = eligible.length === 1
      ? 'Na tento deň máme zatiaľ menu len od jednej reštaurácie.'
      : '';
    startRoll();
  }

  function showWinner(r) {
    const day = r.days[state.date];
    rollEl.hidden = true;
    resultEl.hidden = false;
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
  }

  function closePicker() {
    clearTimers();
    overlay.hidden = true;
  }

  randomBtn.addEventListener('click', openPicker);
  againBtn.addEventListener('click', startRoll);
  closeBtn.addEventListener('click', closePicker);
  overlay.addEventListener('click', e => { if (e.target === overlay) closePicker(); });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !overlay.hidden) closePicker();
  });

  modeEl.addEventListener('click', e => {
    const btn = e.target.closest('button[data-mode]');
    if (!btn) return;
    state.mode = btn.dataset.mode;
    [...modeEl.querySelectorAll('button')].forEach(b => b.classList.toggle('active', b === btn));
    render();
  });

  priceChips.addEventListener('click', e => {
    const btn = e.target.closest('button[data-price]');
    if (!btn) return;
    state.maxPrice = btn.dataset.price ? parseFloat(btn.dataset.price) : null;
    [...priceChips.querySelectorAll('button')].forEach(b => b.classList.toggle('active', b === btn));
    render();
  });

  searchInput.addEventListener('input', () => {
    state.query = searchInput.value || '';
    render();
  });

  dietChips.addEventListener('click', e => {
    const btn = e.target.closest('button[data-veg],button[data-salad],button[data-sun]');
    if (!btn) return;
    const key = btn.dataset.veg ? 'veg' : btn.dataset.salad ? 'salad' : 'sun';
    state[key] = !state[key];
    btn.classList.toggle('active', state[key]);
    render();
  });

  allergenSel.addEventListener('change', () => {
    state.allergen = allergenSel.value || '';
    render();
  });

  // --- poloha firmy ------------------------------------------------------
  function saveOrigin() {
    try {
      if (origin) localStorage.setItem(LOC_KEY, JSON.stringify(origin));
      else localStorage.removeItem(LOC_KEY);
    } catch (e) { /* ignore */ }
  }
  function syncLocUI() {
    locClear.hidden = !origin;
    locInput.value = origin && origin.label ? origin.label : '';
    locInput.placeholder = origin ? 'Poloha firmy nastavená' : 'Adresa firmy – vzdialenosť od firmy';
  }
  async function setOriginFromQuery(q) {
    locInput.value = q;
    origin = null; saveOrigin();
    locInput.placeholder = 'Hľadám adresu…';
    try {
      const url = 'https://nominatim.openstreetmap.org/search?format=jsonv2&limit=1&countrycodes=sk&q=' + encodeURIComponent(q);
      const res = await fetch(url, { headers: { 'Accept-Language': 'sk,sk;q=0.9' } });
      const js = await res.json();
      if (js && js[0]) {
        origin = { lat: parseFloat(js[0].lat), lon: parseFloat(js[0].lon), label: q };
        saveOrigin();
      }
    } catch (e) { origin = null; }
    syncLocUI(); render();
  }
  locInput.addEventListener('change', () => {
    const q = locInput.value.trim();
    if (!q) { origin = null; saveOrigin(); syncLocUI(); render(); return; }
    if (origin && origin.label === q) return;
    setOriginFromQuery(q);
  });
  locClear.addEventListener('click', e => {
    e.preventDefault();
    origin = null; saveOrigin(); locInput.value = ''; syncLocUI(); render();
  });
  syncLocUI();

  // --- zdieľanie + QR ----------------------------------------------------
  const shareBtn = $('#shareBtn'), shareOverlay = $('#share'), qrBox = $('#qrBox'),
    shareUrlEl = $('#shareUrl'), shareCopy = $('#shareCopy'), shareNative = $('#shareNative'),
    shareClose = $('#shareClose');
  const currentUrl = () => location.href.split('#')[0];
  function renderQr(url) {
    try {
      const qr = qrcode(0, 'M'); qr.addData(url); qr.make();
      qrBox.innerHTML = qr.createSvgTag({ cellSize: 6, margin: 2, scalable: true });
    } catch (e) { qrBox.textContent = 'QR kód sa nepodarilo vygenerovať'; }
  }
  shareBtn.addEventListener('click', () => {
    const url = currentUrl();
    shareUrlEl.textContent = url;
    renderQr(url);
    shareNative.hidden = !navigator.share;
    shareCopy.textContent = 'Kopírovať odkaz';
    shareOverlay.hidden = false;
  });
  shareClose.addEventListener('click', () => { shareOverlay.hidden = true; });
  shareOverlay.addEventListener('click', e => { if (e.target === shareOverlay) shareOverlay.hidden = true; });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !shareOverlay.hidden) shareOverlay.hidden = true;
  });
  shareCopy.addEventListener('click', async () => {
    const url = currentUrl();
    try {
      await navigator.clipboard.writeText(url);
      shareCopy.textContent = 'Skopírované ✓';
      setTimeout(() => { shareCopy.textContent = 'Kopírovať odkaz'; }, 1600);
    } catch (e) { window.prompt('Skopíruj odkaz:', url); }
  });
  shareNative.addEventListener('click', async () => {
    try { await navigator.share({ title: 'Obedy ' + CITY_NAME, text: 'Kam dnes na obed?', url: currentUrl() }); }
    catch (e) { /* zrušené */ }
  });

  list.addEventListener('click', e => {
    const btn = e.target.closest('button[data-fav]');
    if (!btn) return;
    const id = btn.dataset.fav;
    if (favs.has(id)) favs.delete(id); else favs.add(id);
    saveFavs();
    render();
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

  if (DATA.generated_at) {
    const gen = new Date(DATA.generated_at);
    $('#generated').textContent = 'Dáta stiahnuté: ' + gen.toLocaleString('sk-SK');
  }

  render();
})();
