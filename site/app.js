/* Highwaymen Finder: reads data/status.json and data/listings.json and draws the page.
   Layout: a ticker across the top of the map, a small grid of numbers beside the map, then the listings.
   The map itself is in map.js; every listing arrives with lat/lon from the daily job (finder/geo.py).
   Listing text comes from other websites, so it is only ever set as text, never as HTML. */
(function () {
  'use strict';

  var SOURCES = { craigslist: 'CRAIGSLIST', ebay: 'EBAY' };
  var STATES = { online: '', needs_key: ': NEEDS KEY', failed: ': DOWN TODAY' };
  var STALE_HOURS = 30; // the sweep runs every morning, so older than this means it missed a day
  var ALL = '*';      // the key of the ALL OF FLORIDA button

  function el(tag, attrs, kids) {
    var node = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (key) {
      if (key === 'text') node.textContent = attrs[key];
      else if (key === 'class') node.className = attrs[key];
      else node.setAttribute(key, attrs[key]);
    });
    (kids || []).forEach(function (kid) { if (kid) node.appendChild(typeof kid === 'string' ? document.createTextNode(kid) : kid); });
    return node;
  }
  function money(amount) { return amount ? '$' + Number(amount).toLocaleString('en-US') : 'ASK'; }
  function safeUrl(url) { return /^(https:\/\/|img\/\d+\.jpg$)/.test(url || '') ? url : null; }
  function pad(n) { return (n < 10 ? '0' : '') + n; }
  function norm(text) { return (text || '').toLowerCase().replace(/[^a-z ]/g, ' ').replace(/\s+/g, ' ').trim(); }
  function isEvent(item) { return (item.flags || []).indexOf('event') >= 0; }
  function byKey(selector, key) { return document.querySelector(selector + '="' + (window.CSS && CSS.escape ? CSS.escape(key) : key) + '"]'); }

  /* The town a listing is in, as a key for grouping ('' when it names none), and as words to show. */
  function townOf(item) { return norm(item.town); }
  function placeName(key) { return key ? key.toUpperCase() : 'TOWN NOT GIVEN'; }
  function hasSpot(item) { return typeof item.lat === 'number' && typeof item.lon === 'number'; }

  var saved = {};
  try { saved = JSON.parse(localStorage.getItem('dads-list') || '{}') || {}; } catch (e) { saved = {}; }
  function keep() { try { localStorage.setItem('dads-list', JSON.stringify(saved)); } catch (e) { /* private browsing */ } }

  // pick: the paintings chosen on the map or in the town list, {ids, label}, or null for all of them
  var state = { status: null, listings: [], pick: null, age: null, wired: false, map: null };
  var count = 0;

  /* How old the sweep is, so a missed morning never passes for today's news. */
  function sweepAge(status) {
    var when = new Date(status.swept_at);
    if (isNaN(when)) return { when: null, stale: false, days: 0, short: String(status.today || '') };
    var hours = (Date.now() - when.getTime()) / 36e5;
    return { when: when, stale: hours > STALE_HOURS, days: Math.floor(hours / 24),
      short: when.toLocaleDateString([], { month: 'short', day: 'numeric' }).toUpperCase() };
  }
  function newWord() { return state.age.stale ? 'NEW ON ' + state.age.short : 'NEW TODAY'; }

  function tile(label, kids) {
    count += 1;
    return el('section', { class: 'tile' }, [el('div', { class: 'lab', text: pad(count) + ' ' + label })].concat(kids));
  }

  /* ---------- ticker across the top of the map ---------- */
  function drawTicker(status, listings) {
    var c = status.counts || {}, sources = status.sources || {}, age = state.age;
    var regions = (sources.craigslist || {}).regions || 0;
    var first = age.stale ? { text: '● LAST SWEEP ' + age.short + ' · ' + age.days + ' DAY' + (age.days === 1 ? '' : 'S') + ' AGO', hot: true }
      : { text: '● SWEEP COMPLETE' + (age.when ? ' ' + age.when.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }).toUpperCase() : '') };
    var items = [first, { text: (c.new_today || 0) + ' ' + newWord(), hot: true }, { text: (c.named || 0) + ' NAMED ARTISTS' },
      { text: (c.read || 0) + ' LISTINGS READ' }, { text: (c.tossed || 0) + ' TOSSED AS JUNK' }];
    if (c.dupes) items.push({ text: c.dupes + ' REPEAT POSTS FOLDED' });
    items.push({ text: regions + ' REGIONS SWEPT' });
    listings.filter(function (i) { return i.status === 'live' && i.group === 'confirmed' && i.first_seen === status.today; })
      .sort(function (a, b) { return (b.price || 0) - (a.price || 0); })
      .forEach(function (i) {
        var what = isEvent(i) ? 'AUCTION OR SALE' : (i.artist || 'UNNAMED ARTIST').toUpperCase();
        var where = i.town || '';
        items.push({ text: (age.stale ? 'NEW ' + age.short : 'NEW') + ': ' + what + (i.price ? ' ' + money(i.price) : '') +
          (where ? ' · ' + where.toUpperCase() : ''), hot: true });
      });
    listings.forEach(function (i) {
      var h = i.price_history || [];
      if (i.status === 'live' && h.length > 1 && h[h.length - 1].date === status.today && h[h.length - 1].price < h[h.length - 2].price) {
        items.push({ text: 'PRICE DROP: ' + (i.artist || i.title).toUpperCase() + ' NOW ' + money(i.price), hot: true });
      }
    });
    Object.keys(sources).forEach(function (name) {
      var st = sources[name].state;
      if (st !== 'online') items.push({ text: (SOURCES[name] || name.toUpperCase()) + (STATES[st] || ': ' + String(st).toUpperCase()), hot: true });
    });
    document.getElementById('ticker-text').textContent = items.map(function (i) { return i.text.replace(/^● /, ''); }).join('. ') + '.';
    var run = document.getElementById('ticker-run');
    run.textContent = '';
    // the items twice, so the loop has no gap
    [0, 1].forEach(function () {
      items.forEach(function (item) {
        run.appendChild(el('span', { class: 'tick-item' + (item.hot ? ' accent' : ''), text: item.text }));
        run.appendChild(el('span', { class: 'tick-sep', text: '◆' }));
      });
    });
    run.style.animationDuration = Math.max(20, Math.round(run.scrollWidth / 2 / 55)) + 's';

    var lanes = document.getElementById('scan-lanes');
    lanes.textContent = '';
    Object.keys(sources).forEach(function (name) {
      var st = sources[name].state;
      lanes.appendChild(el('span', { class: 'lane' + (st === 'online' ? '' : ' off') }, [
        el('span', { 'aria-hidden': 'true', text: '● ' }), (SOURCES[name] || name.toUpperCase()) + (STATES[st] || '')]));
    });
  }

  /* ---------- the little grid beside the map ---------- */
  function mini(label, kids) {
    return el('div', { class: 'mini' }, [el('div', { class: 'lab', text: label })].concat(kids));
  }
  function bars(values, label, titles) {
    var cols = el('div', { class: 'cols', role: 'img', 'aria-label': label });
    var top = Math.max.apply(null, values.concat([1]));
    values.forEach(function (v, index) {
      var bar = el('i', { class: index === values.length - 1 ? 'hot' : '', title: titles[index] });
      bar.style.height = Math.max(10, Math.round(v / top * 100)) + '%';
      cols.appendChild(bar);
    });
    return cols;
  }
  function drawMinis(status, live) {
    var c = status.counts || {}, days = status.daily || [];
    var prices = live.filter(function (i) { return i.price && i.group === 'confirmed'; }).map(function (i) { return i.price; })
      .sort(function (a, b) { return a - b; });
    var minis = document.getElementById('minis');
    minis.textContent = '';
    minis.appendChild(mini(newWord(), [
      el('div', { class: 'big', text: pad(c.new_today || 0) }),
      bars(days.map(function (d) { return d.new; }), 'New paintings found each day: ' +
        days.map(function (d) { return d.date + ' ' + d.new; }).join(', '), days.map(function (d) { return d.date + ': ' + d.new; }))
    ]));
    var kept = c.kept != null ? c.kept : (c.confirmed || 0) + (c.maybe || 0);
    minis.appendChild(mini('NAMED ARTISTS', [
      el('div', { class: 'big accent', text: pad(c.named || 0) }),
      el('div', { class: 'lab', text: 'OF ' + kept + ' KEPT' })
    ]));
    minis.appendChild(mini('ASKING PRICES', prices.length ? [
      bars(prices, prices.length + ' asking prices from ' + money(prices[0]) + ' to ' + money(prices[prices.length - 1]), prices.map(money)),
      el('div', { class: 'row' }, [el('span', { class: 'small', text: money(prices[0]) }), el('span', { class: 'small accent', text: money(prices[prices.length - 1]) })])
    ] : [el('div', { class: 'small', text: 'NO PRICES YET' })]));
    // one dot per listing read: red were kept, white were the same ad posted twice, hollow were tossed
    var read = c.read || 0, dupes = c.dupes != null ? c.dupes : Math.max(0, read - (c.tossed || 0) - kept);
    var total = Math.min(read, 48), scale = read ? total / read : 0;
    var hot = Math.round(kept * scale), white = Math.min(Math.round(dupes * scale), total - hot);
    var sieve = el('div', { class: 'sieve small-dots', 'aria-hidden': 'true' });
    for (var i = 0; i < total; i++) sieve.appendChild(el('i', { class: i < hot ? 'hot' : i < hot + white ? '' : 'out' }));
    minis.appendChild(mini('JUNK TOSSED', [
      el('div', { class: 'big', text: pad(c.tossed || 0) }), sieve,
      el('div', { class: 'lab', text: 'OF ' + read + ' READ' }),
      el('div', { class: 'key' }, [el('span', { class: 'accent', text: '● ' + kept + ' KEPT' }),
        dupes ? el('span', { text: '● ' + dupes + ' REPEATS' }) : null])
    ]));
  }

  /* ---------- map and town list ---------- */
  function picked() { return state.pick ? state.pick.ids : []; }
  function pick(ids, label) {
    var now = picked();
    var same = now.length === ids.length && ids.every(function (id) { return now.indexOf(id) >= 0; });
    state.pick = same ? null : { ids: ids.slice(), label: label };
    draw();
    state.map.focus(state.pick ? state.pick.ids : null);
  }
  function showAll() { state.pick = null; draw(); state.map.focus(null); }
  function townButton(key, label, items, fresh) {
    var ids = items.map(function (i) { return i.id; });
    var pressed = key === ALL ? !state.pick : ids.some(function (id) { return picked().indexOf(id) >= 0; });
    var button = el('button', { class: 'town', type: 'button', 'data-key': key, 'aria-pressed': pressed ? 'true' : 'false' }, [
      el('span', {}, [label, fresh ? el('span', { 'aria-hidden': 'true', text: ' ●' }) : null, fresh ? el('span', { class: 'sr', text: ', new' }) : null]),
      el('b', { text: String(items.length) })]);
    button.addEventListener('click', function () { if (key === ALL) showAll(); else pick(ids, placeName(key)); });
    return button;
  }
  function drawMap(pool) {
    var today = state.status.today;
    state.map.draw(pool.filter(hasSpot).map(function (item) {
      return { id: item.id, lat: item.lat, lon: item.lon, town: item.town ? item.town.toUpperCase() : '',
        fresh: item.first_seen === today && item.status === 'live', approx: item.geo === 'region' || item.geo === 'area' };
    }), picked());

    var byTown = {};
    pool.forEach(function (item) {
      var key = townOf(item);
      byTown[key] = byTown[key] || { key: key, items: [], fresh: false };
      byTown[key].items.push(item);
      if (item.first_seen === today && item.status === 'live') byTown[key].fresh = true;
    });
    var towns = Object.keys(byTown).map(function (key) { return byTown[key]; })
      .sort(function (a, b) { return b.items.length - a.items.length || (a.key < b.key ? -1 : 1); });
    var list = document.getElementById('towns');
    list.textContent = '';
    list.appendChild(townButton(ALL, 'ALL OF FLORIDA', pool, false));
    towns.forEach(function (town) { list.appendChild(townButton(town.key, placeName(town.key), town.items, town.fresh)); });
  }

  /* ---------- listings ---------- */
  function findTile(item) {
    count += 1;
    var id = String(count);
    var isNew = item.first_seen === state.status.today, gone = item.status !== 'live', event = isEvent(item);
    var url = safeUrl(item.url), image = safeUrl(item.image_url);
    var photo = el('div', { class: 'photo' + (image ? '' : ' none') });
    if (image) {
      var img = el('img', { src: image, alt: '', loading: 'lazy', referrerpolicy: 'no-referrer' });
      img.addEventListener('error', function () { photo.className = 'photo none'; img.remove(); });
      photo.appendChild(img);
    }
    var tags = [];
    if (gone) tags.push('GONE');
    else if (isNew) tags.push(state.age.stale ? 'NEW ' + state.age.short : 'NEW');
    if (event) tags.push('AUCTION OR SALE DAY');
    if ((item.flags || []).indexOf('print') >= 0) tags.push('PRINT');
    if ((item.flags || []).indexOf('relisted') >= 0) tags.push('RELISTED');
    var history = item.price_history || [];
    if (history.length > 1 && history[history.length - 1].price < history[history.length - 2].price) tags.push('PRICE DROP');
    var tagLine = el('span', { class: 'tag' });
    tags.forEach(function (tag, index) {
      if (index) tagLine.appendChild(document.createTextNode(' · '));
      tagLine.appendChild(document.createTextNode(tag));
      if (tag === 'NEW') tagLine.appendChild(el('span', { 'aria-hidden': 'true', text: ' ●' }));
    });

    var value = item.artist && state.status.values && state.status.values[item.artist];
    var open = el(url ? 'a' : 'div', url ? { class: 'open', href: url, target: '_blank', rel: 'noopener noreferrer' } : { class: 'open' }, [
      photo, el('div', { class: 'title', id: 't' + id, text: item.title }),
      el('div', { class: 'row' }, [
        el('div', {}, [el('div', { class: 'mid', text: event && !item.price ? 'SEE AD' : money(item.price) }),
          value ? el('div', { class: 'lab', text: 'TYPICAL ' + money(value.value) + ' · ' + value.n + ' SEEN' }) : null]),
        el('div', { class: 'lab', text: item.town ? item.town.toUpperCase() : 'TOWN NOT GIVEN' })
      ])
    ]);

    // the button is named by its own words plus the painting's title, so each one says which painting it saves
    var star = el('span', { 'aria-hidden': 'true' }), words = el('span', { id: 'sv' + id });
    var save = el('button', { class: 'save', type: 'button', 'data-save': item.id, 'aria-labelledby': 'sv' + id + ' t' + id }, [star, words]);
    function paint() {
      var on = !!saved[item.id];
      save.setAttribute('aria-pressed', on ? 'true' : 'false');
      star.textContent = on ? '★ ' : '☆ ';
      words.textContent = on ? 'ON DAD\'S LIST' : 'SAVE FOR DAD';
    }
    paint();
    save.addEventListener('click', function () {
      if (saved[item.id]) delete saved[item.id]; else saved[item.id] = 1;
      keep();
      // only DAD'S LIST needs the grid redrawn (an unsaved painting leaves it); elsewhere just this button changes
      if (document.getElementById('f-show').value === 'saved') draw(); else paint();
    });

    var head = el('div', { class: 'row' }, [
      el('span', { class: 'lab', text: pad(count) + ' ' + (event ? 'AUCTION OR SALE' : (item.artist || 'ARTIST NOT NAMED').toUpperCase()) }),
      tagLine
    ]);
    var node = el('article', { class: 'tile find' + (gone ? ' gone' : ''), 'aria-labelledby': 't' + id }, [head, open, save]);
    node.style.animationDelay = Math.min(count * 0.05, 0.8) + 's';
    return node;
  }

  /* ---------- one pass over everything that depends on the filters ---------- */
  function draw() {
    // the buttons are rebuilt below, so remember which one had focus and give it back after
    var focused = document.activeElement || {};
    var focusTown = focused.getAttribute && focused.getAttribute('data-key');
    var focusSave = focused.getAttribute && focused.getAttribute('data-save');
    var fromClear = focused.className === 'linkish';

    var status = state.status;
    var artist = document.getElementById('f-artist').value, max = Number(document.getElementById('f-price').value) || 0;
    var show = document.getElementById('f-show').value;
    var live = state.listings.filter(function (i) { return i.status === 'live'; });
    var base = show === 'saved' ? state.listings.filter(function (i) { return saved[i.id]; }) : live;
    var pool = base.filter(function (item) {
      if (artist && item.artist !== artist) return false;
      if (max && !(item.price && item.price < max)) return false;
      if (show === 'new' && item.first_seen !== status.today) return false;
      if (show === 'originals' && (item.flags || []).indexOf('print') >= 0) return false;
      return true;
    });
    // a pick that no longer has anything in it is dropped
    if (state.pick && !pool.some(function (item) { return picked().indexOf(item.id) >= 0; })) state.pick = null;

    drawMap(pool);
    var shown = pool.filter(function (item) { return !state.pick || picked().indexOf(item.id) >= 0; });

    var hint = document.getElementById('map-hint');
    hint.textContent = '';
    if (!pool.length) hint.textContent = 'NOTHING TO MAP';
    else if (state.pick) hint.appendChild(el('a', { class: 'linkish', href: '#list-title', text: shown.length + ' SHOWING BELOW ↓' }));
    else hint.textContent = 'TAP A PIN OR A TOWN';

    var note = document.getElementById('list-note');
    note.textContent = '';
    note.appendChild(document.createTextNode(shown.length + ' SHOWING' +
      (state.pick ? ' · IN ' + state.pick.label + ' ' : '')));
    if (state.pick) {
      var clear = el('button', { class: 'linkish', type: 'button', text: 'SHOW ALL FLORIDA' });
      clear.addEventListener('click', showAll);
      note.appendChild(clear);
    }

    count = 0;
    var grid = document.getElementById('grid');
    grid.textContent = '';
    var confirmed = shown.filter(function (i) { return i.group === 'confirmed'; });
    var maybe = shown.filter(function (i) { return i.group !== 'confirmed'; });
    confirmed.forEach(function (item) { grid.appendChild(findTile(item)); });
    if (!shown.length) {
      var nSaved = Object.keys(saved).length, text;
      if (show === 'saved' && !nSaved) text = 'NOTHING SAVED YET. TAP "SAVE FOR DAD" ON A PAINTING.';
      else if (show === 'saved') text = nSaved + ' SAVED · NONE MATCH THESE FILTERS.';
      else if (!live.length) text = 'NOTHING FOR SALE IN THIS SWEEP.';
      else text = 'NO PAINTINGS MATCH. TRY A WIDER FILTER.';
      grid.appendChild(tile(show === 'saved' ? 'DAD\'S LIST' : 'NOTHING HERE', [el('div', { class: 'mid fill', text: text })]));
    }
    if (maybe.length) {
      grid.appendChild(el('div', { class: 'section', text: 'MAYBE · LOOSE MATCHES, NOT CONFIRMED' }));
      maybe.forEach(function (item) { grid.appendChild(findTile(item)); });
    }

    var back = null;
    if (fromClear) back = byKey('#towns [data-key', ALL);
    else if (focusTown != null) back = byKey('#towns [data-key', focusTown) || byKey('#towns [data-key', ALL);
    else if (focusSave) back = byKey('#grid [data-save', focusSave) || document.getElementById('list-title');
    if (back) back.focus();
  }

  function start(status, data) {
    state.status = status; state.listings = data.listings || []; state.age = sweepAge(status);
    var age = state.age, when = age.when;
    var stamp = when ? when.toLocaleString([], { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : status.today;
    document.getElementById('swept').textContent = age.stale
      ? 'Last sweep ' + stamp + ' · ' + age.days + ' day' + (age.days === 1 ? '' : 's') + ' old' : 'Swept ' + stamp;
    document.getElementById('briefing').textContent = (status.briefing || []).join(' ');
    if (!state.map) {
      state.map = window.HWMap(document.getElementById('map-frame'), function (ids, towns) {
        pick(ids, towns.length ? towns.join(' + ') : 'THE PICKED SPOT');
      });
    }
    document.getElementById('filters').hidden = false;
    drawTicker(status, state.listings);
    drawMinis(status, state.listings.filter(function (i) { return i.status === 'live'; }));
    var artists = {};
    state.listings.forEach(function (i) { if (i.artist) artists[i.artist] = 1; });
    var select = document.getElementById('f-artist');
    while (select.options.length > 1) select.remove(1);
    Object.keys(artists).sort().forEach(function (name) { select.appendChild(el('option', { value: name, text: name.toUpperCase() })); });
    if (!state.wired) {
      state.wired = true;
      document.getElementById('filters').addEventListener('change', draw);
      document.getElementById('filters').addEventListener('submit', function (event) { event.preventDefault(); });
    }
    // the tiles rise in once, on the first paint; later redraws (filters, towns) swap them without replaying it
    document.body.classList.add('intro');
    draw();
    setTimeout(function () { document.body.classList.remove('intro'); }, 1600);
  }

  /* No data: say why, and offer another try when it was the connection rather than a sweep that never ran. */
  function failed(neverRan) {
    document.getElementById('swept').textContent = neverRan ? 'The morning sweep has not run yet' : 'Could not load the sweep';
    document.getElementById('ticker-text').textContent = neverRan ? 'Waiting for the first sweep.' : 'Could not load the sweep.';
    var run = document.getElementById('ticker-run');
    run.textContent = '';
    run.appendChild(el('span', { class: 'tick-item', text: neverRan ? 'WAITING FOR THE FIRST SWEEP' : 'COULD NOT LOAD THE SWEEP' }));
    document.getElementById('map-hint').textContent = 'NOTHING TO MAP';
    document.getElementById('filters').hidden = true;
    var grid = document.getElementById('grid');
    grid.textContent = '';
    var kids = [el('div', { class: 'mid', text: neverRan ? 'NO DATA YET. THE FIRST SWEEP FILLS THIS PAGE.' : 'COULDN\'T LOAD THE SWEEP. CHECK THE CONNECTION.' })];
    if (!neverRan) {
      var again = el('button', { class: 'save', type: 'button', text: 'TRY AGAIN' });
      again.addEventListener('click', function () { again.disabled = true; again.textContent = 'LOADING…'; load(); });
      kids.push(again);
    }
    grid.appendChild(el('section', { class: 'tile' }, kids));
  }

  function load() {
    Promise.all([fetch('data/status.json', { cache: 'no-cache' }), fetch('data/listings.json', { cache: 'no-cache' })])
      .then(function (replies) {
        if (replies[0].status === 404) throw { neverRan: true };
        replies.forEach(function (r) { if (!r.ok) throw new Error(r.status); });
        return Promise.all(replies.map(function (r) { return r.json(); }));
      })
      .then(function (parts) { start(parts[0], parts[1]); })
      .catch(function (err) { failed(!!(err && err.neverRan)); });
  }
  load();
})();
