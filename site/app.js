/* Highwaymen Finder: reads data/status.json and data/listings.json and draws the tiles.
   Listing text comes from other websites, so it is only ever set as text, never as HTML. */
(function () {
  'use strict';

  var FLORIDA = 'M10 12 L140 12 L145 29 L280 37 L290 26 L317 29 L320 52 L325 75 L340 116 L362 160 L360 180 L371 206 L375 218 L380 232 L388 261 L384 315 L370 348 L345 352 L335 351 L300 296 L290 273 L275 249 L262 226 L252 209 L248 186 L255 133 L238 122 L210 87 L180 67 L140 93 L120 90 L105 64 L65 48 L25 52 L10 52Z';
  // [longitude, latitude] for towns and for Craigslist regions (used when the town is not in the list)
  var PLACES = {
    'jensen beach': [-80.23, 27.25], 'stuart': [-80.25, 27.2], 'port saint lucie': [-80.35, 27.29], 'port st lucie': [-80.35, 27.29],
    'fort pierce': [-80.33, 27.45], 'vero beach': [-80.4, 27.64], 'sebastian': [-80.47, 27.82], 'melbourne': [-80.6, 28.08],
    'cocoa': [-80.74, 28.39], 'titusville': [-80.81, 28.61], 'daytona beach': [-81.02, 29.21], 'ormond beach': [-81.06, 29.29],
    'st augustine': [-81.31, 29.9], 'saint augustine': [-81.31, 29.9], 'jacksonville': [-81.66, 30.33], 'orlando': [-81.38, 28.54],
    'mount dora': [-81.64, 28.8], 'ocala': [-82.14, 29.19], 'gainesville': [-82.32, 29.65], 'tampa': [-82.46, 27.95],
    'st petersburg': [-82.64, 27.77], 'clearwater': [-82.8, 27.97], 'sarasota': [-82.53, 27.34], 'fort myers': [-81.87, 26.64],
    'naples': [-81.79, 26.14], 'west palm beach': [-80.05, 26.71], 'boynton beach': [-80.07, 26.53], 'boca raton': [-80.1, 26.37],
    'fort lauderdale': [-80.14, 26.12], 'miami': [-80.19, 25.76], 'key west': [-81.78, 24.56], 'lakeland': [-81.95, 28.04],
    'tallahassee': [-84.28, 30.44], 'pensacola': [-87.22, 30.42], 'panama city': [-85.66, 30.16], 'okeechobee': [-80.83, 27.24]
  };
  var REGIONS = {
    treasure: 'fort pierce', spacecoast: 'melbourne', daytona: 'daytona beach', staugustine: 'st augustine', keys: 'key west',
    fortmyers: 'fort myers', panamacity: 'panama city', okaloosa: 'pensacola', lakecity: 'gainesville', cfl: 'okeechobee'
  };
  var SOURCES = { craigslist: 'CRAIGSLIST', ebay: 'EBAY' };
  var STATES = { online: '', needs_key: ': NEEDS KEY', failed: ': DOWN TODAY' };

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
  function safeUrl(url) { return /^https:\/\//.test(url || '') ? url : null; }
  function pad(n) { return (n < 10 ? '0' : '') + n; }
  function where(item) {
    var town = (item.town || '').toLowerCase().replace(/[^a-z ]/g, '').trim();
    return PLACES[town] || PLACES[REGIONS[item.region] || item.region] || null;
  }

  var saved = {};
  try { saved = JSON.parse(localStorage.getItem('dads-list') || '{}'); } catch (e) { saved = {}; }
  function keep() { try { localStorage.setItem('dads-list', JSON.stringify(saved)); } catch (e) { /* private mode */ } }

  var state = { status: null, listings: [] };
  var count = 0;
  function tile(label, kids, extra) {
    count += 1;
    var node = el('section', { class: 'tile ' + (extra || '') }, [el('div', { class: 'lab', text: pad(count) + ' ' + label })].concat(kids));
    node.style.animationDelay = Math.min(count * 0.05, 0.8) + 's';
    return node;
  }
  function stat(label, value, hot) {
    return el('div', {}, [el('div', { class: 'lab', text: label }), el('div', { class: 'mid' + (hot ? ' accent' : ''), text: String(value) })]);
  }

  function statusTile(status) {
    var wave = el('div', { class: 'wave fill', 'aria-hidden': 'true' });
    for (var i = 0; i < 30; i++) {
      var bar = el('i', { class: i > 8 && i < 14 ? 'hot' : '' });
      bar.style.height = Math.round(30 + 60 * Math.abs(Math.sin(i * 0.9))) + '%';
      bar.style.animationDuration = (0.5 + (i % 5) * 0.14) + 's';
      bar.style.animationDelay = (-(i % 7) * 0.13) + 's';
      wave.appendChild(bar);
    }
    var regions = (status.sources.craigslist || {}).regions || 0;
    return tile('FINDER STATUS', [
      el('div', { class: 'mid', text: 'SWEPT' }), wave,
      el('div', { class: 'three' }, [stat('REGIONS', regions), stat('READ', status.counts.read), stat('NAMED', status.counts.named, true)])
    ]);
  }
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
  function sourcesTile(status) {
    var names = Object.keys(status.sources);
    var lanes = el('div', { class: 'lanes' }, names.map(function (name) {
      var st = status.sources[name].state;
      return el('div', { class: st === 'online' ? '' : 'off', text: '● ' + (SOURCES[name] || name.toUpperCase()) + (STATES[st] || '') });
    }));
    var ring = el('div', { class: 'ring' }, [el('div', {}, [el('div', { class: 'mid', text: String(names.length) }), el('div', { class: 'lab', text: 'LANES' })])]);
    var row = el('div', { class: 'fill' }, [ring, lanes]);
    row.style.cssText = 'display:flex;align-items:center;gap:18px';
    return tile('SOURCES', [row]);
  }
  function mapTile(live) {
    var map = svg('svg', { viewBox: '0 0 400 365', class: 'map', role: 'img', 'aria-label': 'Map of Florida with a dot for each painting found' });
    map.appendChild(svg('path', { d: FLORIDA }));
    var towns = {};
    live.forEach(function (item) {
      var spot = where(item);
      if (!spot) return;
      var key = spot.join(',');
      if (!towns[key]) {
        towns[key] = { n: 0, name: item.town || item.region };
        var x = (spot[0] + 87.8) * 50, y = (31.2 - spot[1]) * 58;
        map.appendChild(svg('circle', { cx: x, cy: y, r: 7 }));
        if (item.first_seen === state.status.today) map.appendChild(svg('circle', { cx: x, cy: y, r: 4, class: 'ping' }));
      }
      towns[key].n += 1;
    });
    var ranked = Object.keys(towns).map(function (key) { return towns[key]; }).sort(function (a, b) { return b.n - a.n; }).slice(0, 2);
    return tile('WHERE THEY ARE', [map, el('div', { class: 'row' }, ranked.map(function (town) { return stat(town.name.toUpperCase(), town.n); }))]);
  }
  function pricesTile(live) {
    var prices = live.filter(function (i) { return i.price && i.group === 'confirmed'; }).map(function (i) { return i.price; }).sort(function (a, b) { return a - b; });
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
        el('div', { class: 'lab', text: (item.town || item.region || '').toUpperCase() })
      ])
    ]);
    var save = el('button', { class: 'save', type: 'button', 'aria-pressed': saved[item.id] ? 'true' : 'false', text: saved[item.id] ? '★ ON DAD\'S LIST' : '☆ SAVE FOR DAD' });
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

  function draw() {
    var status = state.status, grid = document.getElementById('grid');
    var artist = document.getElementById('f-artist').value, max = Number(document.getElementById('f-price').value) || 0;
    var show = document.getElementById('f-show').value;
    var live = state.listings.filter(function (i) { return i.status === 'live'; });
    var pool = show === 'saved' ? state.listings.filter(function (i) { return saved[i.id]; }) : live;
    var shown = pool.filter(function (item) {
      if (artist && item.artist !== artist) return false;
      if (max && !(item.price && item.price < max)) return false;
      if (show === 'new' && item.first_seen !== status.today) return false;
      if (show === 'originals' && (item.flags || []).indexOf('print') >= 0) return false;
      return true;
    });
    count = 0;
    grid.textContent = '';
    [statusTile(status), newTile(status), sourcesTile(status), mapTile(live)].forEach(function (node) { grid.appendChild(node); });
    var confirmed = shown.filter(function (i) { return i.group === 'confirmed'; });
    var maybe = shown.filter(function (i) { return i.group !== 'confirmed'; });
    confirmed.forEach(function (item) { grid.appendChild(findTile(item)); });
    if (!confirmed.length) grid.appendChild(tile(show === 'saved' ? 'DAD\'S LIST' : 'NOTHING HERE', [
      el('div', { class: 'mid fill', text: show === 'saved' ? 'NOTHING SAVED YET. TAP "SAVE FOR DAD" ON A PAINTING.' : 'NO PAINTINGS MATCH. TRY A WIDER FILTER.' })]));
    if (maybe.length) {
      grid.appendChild(el('div', { class: 'section', text: 'MAYBE · LOOSE MATCHES, NOT CONFIRMED' }));
      maybe.forEach(function (item) { grid.appendChild(findTile(item)); });
    }
    grid.appendChild(pricesTile(live));
    grid.appendChild(junkTile(status));
  }

  function start(status, data) {
    state.status = status; state.listings = data.listings || [];
    var when = new Date(status.swept_at);
    document.getElementById('swept').textContent = 'Swept ' + (isNaN(when) ? status.today : when.toLocaleString([], { weekday: 'short', hour: 'numeric', minute: '2-digit' }));
    document.getElementById('briefing').textContent = (status.briefing || []).join(' ');
    var artists = {};
    state.listings.forEach(function (i) { if (i.artist && i.status === 'live') artists[i.artist] = 1; });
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
      document.getElementById('grid').appendChild(el('section', { class: 'tile' }, [el('div', { class: 'mid', text: 'NO DATA YET. THE FIRST SWEEP FILLS THIS PAGE.' })]));
    });
})();
