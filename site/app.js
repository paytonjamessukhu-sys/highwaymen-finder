/* Highwaymen Finder: reads data/status.json and data/listings.json and draws the page.
   Layout: scanning bar, then the map, then the listings, then the numbers.
   Listing text comes from other websites, so it is only ever set as text, never as HTML. */
(function () {
  'use strict';

  var FLORIDA = 'M10 12 L140 12 L145 29 L280 37 L290 26 L317 29 L320 52 L325 75 L340 116 L362 160 L360 180 L371 206 L375 218 L380 232 L388 261 L384 315 L370 348 L345 352 L335 351 L300 296 L290 273 L275 249 L262 226 L252 209 L248 186 L255 133 L238 122 L210 87 L180 67 L140 93 L120 90 L105 64 L65 48 L25 52 L10 52Z';
  // [longitude, latitude] of towns, plus the Craigslist regions' home towns (used when a listing gives no town)
  var PLACES = {
    'jensen beach': [-80.23, 27.25], 'stuart': [-80.25, 27.2], 'port saint lucie': [-80.35, 27.29], 'hobe sound': [-80.14, 27.06],
    'fort pierce': [-80.33, 27.45], 'vero beach': [-80.4, 27.64], 'sebastian': [-80.47, 27.82], 'palm bay': [-80.59, 28.03],
    'melbourne': [-80.6, 28.08], 'cocoa': [-80.74, 28.39], 'titusville': [-80.81, 28.61], 'new smyrna beach': [-80.93, 29.03],
    'daytona beach': [-81.02, 29.21], 'ormond beach': [-81.06, 29.29], 'palm coast': [-81.21, 29.58], 'st augustine': [-81.31, 29.9],
    'jacksonville': [-81.66, 30.33], 'orlando': [-81.38, 28.54], 'winter park': [-81.34, 28.6], 'mount dora': [-81.64, 28.8],
    'deland': [-81.3, 29.03], 'sanford': [-81.27, 28.8], 'ocala': [-82.14, 29.19], 'gainesville': [-82.32, 29.65],
    'lake city': [-82.64, 30.19], 'tampa': [-82.46, 27.95], 'st petersburg': [-82.64, 27.77], 'clearwater': [-82.8, 27.97],
    'lakeland': [-81.95, 28.04], 'sarasota': [-82.53, 27.34], 'bradenton': [-82.57, 27.5], 'fort myers': [-81.87, 26.64],
    'cape coral': [-81.95, 26.56], 'naples': [-81.79, 26.14], 'okeechobee': [-80.83, 27.24], 'jupiter': [-80.09, 26.93],
    'west palm beach': [-80.05, 26.71], 'lake worth': [-80.07, 26.62], 'boynton beach': [-80.07, 26.53], 'delray beach': [-80.07, 26.46],
    'boca raton': [-80.1, 26.37], 'fort lauderdale': [-80.14, 26.12], 'hollywood': [-80.15, 26.01], 'miami': [-80.19, 25.76],
    'homestead': [-80.48, 25.47], 'key west': [-81.78, 24.56], 'tallahassee': [-84.28, 30.44], 'panama city': [-85.66, 30.16],
    'pensacola': [-87.22, 30.42], 'fort walton beach': [-86.62, 30.42]
  };
  var ALIASES = {
    'port st lucie': 'port saint lucie', 'psl': 'port saint lucie', 'saint augustine': 'st augustine', 'st augustine beach': 'st augustine',
    'saint petersburg': 'st petersburg', 'st pete': 'st petersburg', 'daytona': 'daytona beach', 'ft pierce': 'fort pierce',
    'ft lauderdale': 'fort lauderdale', 'ft myers': 'fort myers', 'ormond': 'ormond beach', 'vero': 'vero beach'
  };
  var REGIONS = {
    miami: 'miami', treasure: 'fort pierce', orlando: 'orlando', tampa: 'tampa', jacksonville: 'jacksonville', daytona: 'daytona beach',
    spacecoast: 'melbourne', fortmyers: 'fort myers', sarasota: 'sarasota', gainesville: 'gainesville', ocala: 'ocala',
    tallahassee: 'tallahassee', pensacola: 'pensacola', lakeland: 'lakeland', keys: 'key west', staugustine: 'st augustine',
    panamacity: 'panama city', okaloosa: 'fort walton beach', lakecity: 'lake city', cfl: 'okeechobee'
  };
  var SOURCES = { craigslist: 'CRAIGSLIST', ebay: 'EBAY' };
  var STATES = { online: '', needs_key: ': NEEDS KEY', failed: ': DOWN TODAY' };
  var CLUSTER = 20; // towns closer than this on the map share one dot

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
  function svg(tag, attrs) {
    var node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    Object.keys(attrs).forEach(function (key) { node.setAttribute(key, attrs[key]); });
    return node;
  }
  function money(amount) { return amount ? '$' + Number(amount).toLocaleString('en-US') : 'ASK'; }
  function safeUrl(url) { return /^(https:\/\/|img\/\d+\.jpg$)/.test(url || '') ? url : null; }
  function pad(n) { return (n < 10 ? '0' : '') + n; }
  function norm(text) { return (text || '').toLowerCase().replace(/[^a-z ]/g, ' ').replace(/\s+/g, ' ').trim(); }

  /* Which place a listing is in: its own town if we know where that is, else its Craigslist region's town, else ''. */
  function placeOf(item) {
    var town = norm(item.town);
    town = ALIASES[town] || town;
    if (PLACES[town]) return town;
    var region = REGIONS[item.region] || '';
    return PLACES[region] ? region : '';
  }
  function placeName(key) { return key ? key.toUpperCase() : 'TOWN NOT GIVEN'; }
  function onMap(key) { var p = PLACES[key]; return [(p[0] + 87.8) * 50, (31.2 - p[1]) * 58]; }

  var saved = {};
  try { saved = JSON.parse(localStorage.getItem('dads-list') || '{}') || {}; } catch (e) { saved = {}; }
  function keep() { try { localStorage.setItem('dads-list', JSON.stringify(saved)); } catch (e) { /* private browsing */ } }

  var state = { status: null, listings: [], towns: [] };
  var count = 0;

  function stat(label, value, hot) {
    return el('div', {}, [el('div', { class: 'lab', text: label }), el('div', { class: 'mid' + (hot ? ' accent' : ''), text: String(value) })]);
  }
  function tile(label, kids) {
    count += 1;
    var node = el('section', { class: 'tile' }, [el('div', { class: 'lab', text: pad(count) + ' ' + label })].concat(kids));
    node.style.animationDelay = Math.min(count * 0.05, 0.8) + 's';
    return node;
  }

  /* ---------- scanning bar ---------- */
  function drawScan(status) {
    var c = status.counts, regions = (status.sources.craigslist || {}).regions || 0;
    var when = new Date(status.swept_at);
    document.getElementById('scan-state').textContent = 'SWEEP COMPLETE' +
      (isNaN(when) ? '' : ' · ' + when.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }).toUpperCase());
    var stats = document.getElementById('scan-stats');
    stats.textContent = '';
    [stat('REGIONS', regions), stat('READ', c.read), stat('TOSSED', c.tossed), stat('KEPT', c.confirmed + c.maybe),
      stat('NAMED', c.named, true)].forEach(function (node) { stats.appendChild(node); });
    var lanes = document.getElementById('scan-lanes');
    lanes.textContent = '';
    Object.keys(status.sources).forEach(function (name) {
      var st = status.sources[name].state;
      lanes.appendChild(el('span', { class: 'lane' + (st === 'online' ? '' : ' off'), text: '● ' + (SOURCES[name] || name.toUpperCase()) + (STATES[st] || '') }));
    });
  }

  /* ---------- map ---------- */
  function sameTowns(keys) {
    return keys.length === state.towns.length && keys.every(function (key) { return state.towns.indexOf(key) >= 0; });
  }
  function pickTowns(keys) {
    state.towns = sameTowns(keys) ? [] : keys.slice();
    draw();
  }
  function drawMap(pool) {
    var byTown = {};
    pool.forEach(function (item) {
      var key = placeOf(item);
      byTown[key] = byTown[key] || { key: key, n: 0, fresh: false };
      byTown[key].n += 1;
      if (item.first_seen === state.status.today && item.status === 'live') byTown[key].fresh = true;
    });
    var towns = Object.keys(byTown).map(function (key) { return byTown[key]; })
      .sort(function (a, b) { return b.n - a.n || (a.key < b.key ? -1 : 1); });

    // one dot per cluster of nearby towns, biggest first
    var clusters = [];
    towns.forEach(function (town) {
      if (!town.key) return;
      var p = onMap(town.key), home = null;
      for (var i = 0; i < clusters.length; i++) {
        if (Math.hypot(clusters[i].x - p[0], clusters[i].y - p[1]) < CLUSTER) { home = clusters[i]; break; }
      }
      if (home) { home.keys.push(town.key); home.n += town.n; home.fresh = home.fresh || town.fresh; }
      else clusters.push({ x: p[0], y: p[1], keys: [town.key], n: town.n, fresh: town.fresh });
    });
    var spots = document.getElementById('spots');
    spots.textContent = '';
    clusters.slice().reverse().forEach(function (cluster) {
      var r = 9 + Math.min(cluster.n, 6) * 1.5;
      var on = state.towns.length && cluster.keys.every(function (key) { return state.towns.indexOf(key) >= 0; });
      var g = svg('g', { class: 'spot' + (on ? ' on' : ''), 'aria-hidden': 'true' });
      if (cluster.fresh) g.appendChild(svg('circle', { cx: cluster.x, cy: cluster.y, r: r, class: 'halo' }));
      g.appendChild(svg('circle', { cx: cluster.x, cy: cluster.y, r: r, class: 'core' }));
      var label = svg('text', { x: cluster.x, y: cluster.y + 4, 'text-anchor': 'middle' });
      label.textContent = String(cluster.n);
      g.appendChild(label);
      var name = svg('title', {});
      name.textContent = cluster.keys.map(placeName).join(' + ');
      g.appendChild(name);
      g.addEventListener('click', function () { pickTowns(cluster.keys); });
      spots.appendChild(g);
    });

    var list = document.getElementById('towns');
    list.textContent = '';
    var all = el('button', { class: 'town', type: 'button', 'aria-pressed': state.towns.length ? 'false' : 'true' },
      [el('span', { text: 'ALL OF FLORIDA' }), el('b', { text: String(pool.length) })]);
    all.addEventListener('click', function () { state.towns = []; draw(); });
    list.appendChild(all);
    towns.forEach(function (town) {
      var button = el('button', { class: 'town', type: 'button', 'aria-pressed': sameTowns([town.key]) ? 'true' : 'false' },
        [el('span', { text: placeName(town.key) + (town.fresh ? ' ●' : '') }), el('b', { text: String(town.n) })]);
      button.addEventListener('click', function () { pickTowns([town.key]); });
      list.appendChild(button);
    });
    document.getElementById('map-hint').textContent = pool.length ? 'TAP A DOT OR A TOWN' : 'NOTHING TO MAP';
  }

  /* ---------- listings ---------- */
  function findTile(item) {
    var isNew = item.first_seen === state.status.today, gone = item.status !== 'live';
    var url = safeUrl(item.url), image = safeUrl(item.image_url);
    var photo = el('div', { class: 'photo' + (image ? '' : ' none') });
    if (image) {
      var img = el('img', { src: image, alt: '', loading: 'lazy', referrerpolicy: 'no-referrer' });
      img.addEventListener('error', function () { photo.className = 'photo none'; img.remove(); });
      photo.appendChild(img);
    }
    var tags = [];
    if (gone) tags.push('GONE');
    else if (isNew) tags.push('NEW ●');
    if ((item.flags || []).indexOf('print') >= 0) tags.push('PRINT');
    if ((item.flags || []).indexOf('relisted') >= 0) tags.push('RELISTED');
    var history = item.price_history || [];
    if (history.length > 1 && history[history.length - 1].price < history[history.length - 2].price) tags.push('PRICE DROP');
    var value = item.artist && state.status.values && state.status.values[item.artist];
    var open = el(url ? 'a' : 'div', url ? { class: 'open', href: url, target: '_blank', rel: 'noopener noreferrer' } : { class: 'open' }, [
      photo, el('div', { class: 'title', text: item.title }),
      el('div', { class: 'row' }, [
        el('div', {}, [el('div', { class: 'mid', text: money(item.price) }),
          value ? el('div', { class: 'lab', text: 'TYPICAL ' + money(value.value) + ' · ' + value.n + ' SEEN' }) : null]),
        el('div', { class: 'lab', text: (item.town || placeName(placeOf(item))).toUpperCase() })
      ])
    ]);
    var save = el('button', { class: 'save', type: 'button', 'aria-pressed': saved[item.id] ? 'true' : 'false',
      text: saved[item.id] ? '★ ON DAD\'S LIST' : '☆ SAVE FOR DAD' });
    save.addEventListener('click', function () {
      if (saved[item.id]) delete saved[item.id]; else saved[item.id] = 1;
      keep(); draw();
    });
    count += 1;
    var head = el('div', { class: 'row' }, [
      el('span', { class: 'lab', text: pad(count) + ' ' + (item.artist || 'ARTIST NOT NAMED').toUpperCase() }),
      el('span', { class: 'tag', text: tags.join(' · ') })
    ]);
    var node = el('article', { class: 'tile find' + (gone ? ' gone' : '') }, [head, open, save]);
    node.style.animationDelay = Math.min(count * 0.05, 0.8) + 's';
    return node;
  }

  /* ---------- the numbers ---------- */
  function newTile(status) {
    var cols = el('div', { class: 'cols fill', role: 'img', 'aria-label': 'New paintings found each day' });
    var days = status.daily || [];
    var top = Math.max.apply(null, days.map(function (d) { return d.new; }).concat([1]));
    days.forEach(function (day, index) {
      var bar = el('i', { class: index === days.length - 1 ? 'hot' : '', title: day.date + ': ' + day.new });
      bar.style.height = Math.max(8, Math.round(day.new / top * 100)) + '%';
      cols.appendChild(bar);
    });
    return tile('NEW TODAY', [
      el('div', {}, [el('div', { class: 'big', text: pad(status.counts.new_today) }), el('div', { class: 'lab', text: 'PAINTINGS' })]),
      cols, el('div', { class: 'lab', text: days.length + ' DAY' + (days.length === 1 ? '' : 'S') + ' OF HISTORY · TODAY IN RED' })
    ]);
  }
  function pricesTile(live) {
    var prices = live.filter(function (i) { return i.price && i.group === 'confirmed'; }).map(function (i) { return i.price; })
      .sort(function (a, b) { return a - b; });
    if (!prices.length) return tile('ASKING PRICES', [el('div', { class: 'mid fill', text: 'NO PRICES YET' })]);
    var cols = el('div', { class: 'cols fill', role: 'img', 'aria-label': 'Asking prices from lowest to highest' });
    prices.forEach(function (price, index) {
      var bar = el('i', { class: index === prices.length - 1 ? 'hot' : '', title: money(price) });
      bar.style.height = Math.max(8, Math.round(price / prices[prices.length - 1] * 100)) + '%';
      cols.appendChild(bar);
    });
    return tile('ASKING PRICES', [cols, el('div', { class: 'row' }, [stat('LOW', money(prices[0])), stat('HIGH', money(prices[prices.length - 1]), true)])]);
  }
  function junkTile(status) {
    var c = status.counts, total = Math.min(c.read, 96);
    var sieve = el('div', { class: 'sieve', 'aria-hidden': 'true' });
    var scale = c.read ? total / c.read : 0;
    var named = Math.round(c.named * scale), tossed = Math.round(c.tossed * scale);
    for (var i = 0; i < total; i++) sieve.appendChild(el('i', { class: i < named ? 'hot' : i >= total - tossed ? 'out' : '' }));
    return tile('JUNK FILTER', [
      el('div', { class: 'fill' }, [sieve]),
      el('div', { class: 'row' }, [stat('TOSSED', c.tossed), stat('KEPT', c.confirmed + c.maybe, true)]),
      el('div', { class: 'lab', text: 'BUYING ADS · WANTED ADS · "STYLE OF"' })
    ]);
  }

  /* ---------- one pass over everything that depends on the filters ---------- */
  function draw() {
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
    // a town choice that no longer has anything in it is dropped
    var present = {};
    pool.forEach(function (item) { present[placeOf(item)] = 1; });
    state.towns = state.towns.filter(function (key) { return present[key]; });

    drawMap(pool);
    var shown = pool.filter(function (item) { return !state.towns.length || state.towns.indexOf(placeOf(item)) >= 0; });

    var note = document.getElementById('list-note');
    note.textContent = '';
    note.appendChild(document.createTextNode(shown.length + ' SHOWING' +
      (state.towns.length ? ' · IN ' + state.towns.map(placeName).join(' + ') + ' ' : '')));
    if (state.towns.length) {
      var clear = el('button', { class: 'linkish', type: 'button', text: 'SHOW ALL FLORIDA' });
      clear.addEventListener('click', function () { state.towns = []; draw(); });
      note.appendChild(clear);
    }

    count = 0;
    var grid = document.getElementById('grid');
    grid.textContent = '';
    var confirmed = shown.filter(function (i) { return i.group === 'confirmed'; });
    var maybe = shown.filter(function (i) { return i.group !== 'confirmed'; });
    confirmed.forEach(function (item) { grid.appendChild(findTile(item)); });
    if (!confirmed.length) grid.appendChild(tile(show === 'saved' ? 'DAD\'S LIST' : 'NOTHING HERE', [
      el('div', { class: 'mid fill', text: show === 'saved' ? 'NOTHING SAVED YET. TAP "SAVE FOR DAD" ON A PAINTING.' : 'NO PAINTINGS MATCH. TRY A WIDER FILTER.' })]));
    if (maybe.length) {
      grid.appendChild(el('div', { class: 'section', text: 'MAYBE · LOOSE MATCHES, NOT CONFIRMED' }));
      maybe.forEach(function (item) { grid.appendChild(findTile(item)); });
    }

    var extras = document.getElementById('extras');
    extras.textContent = '';
    [newTile(status), pricesTile(live), junkTile(status)].forEach(function (node) { extras.appendChild(node); });
  }

  function start(status, data) {
    state.status = status; state.listings = data.listings || [];
    var when = new Date(status.swept_at);
    document.getElementById('swept').textContent = 'Swept ' + (isNaN(when) ? status.today :
      when.toLocaleString([], { weekday: 'short', hour: 'numeric', minute: '2-digit' }));
    document.getElementById('briefing').textContent = (status.briefing || []).join(' ');
    document.getElementById('florida').setAttribute('d', FLORIDA);
    drawScan(status);
    var artists = {};
    state.listings.forEach(function (i) { if (i.artist) artists[i.artist] = 1; });
    var select = document.getElementById('f-artist');
    Object.keys(artists).sort().forEach(function (name) { select.appendChild(el('option', { value: name, text: name.toUpperCase() })); });
    document.getElementById('filters').addEventListener('change', draw);
    document.getElementById('filters').addEventListener('submit', function (event) { event.preventDefault(); });
    draw();
  }

  Promise.all([fetch('data/status.json'), fetch('data/listings.json')])
    .then(function (replies) { return Promise.all(replies.map(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })); })
    .then(function (parts) { start(parts[0], parts[1]); })
    .catch(function () {
      document.getElementById('swept').textContent = 'The morning sweep has not run yet';
      document.getElementById('scan-state').textContent = 'WAITING FOR THE FIRST SWEEP';
      document.getElementById('grid').appendChild(el('section', { class: 'tile' }, [el('div', { class: 'mid', text: 'NO DATA YET. THE FIRST SWEEP FILLS THIS PAGE.' })]));
    });
})();
