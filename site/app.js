/* Highwaymen Finder: reads data/status.json and data/listings.json and draws the page.
   Order: today's numbers, a strip of the best deals, quick filters that stay in view, the map with a row of
   towns, then a two-column grid of paintings. Tapping a painting opens its details in a sheet.
   The map itself is in map.js; every listing arrives with lat/lon from the daily job (finder/geo.py).
   Listing text comes from other websites, so it is only ever set as text, never as HTML. */
(function () {
  'use strict';

  var SOURCES = { craigslist: 'Craigslist', ebay: 'eBay', floridahighwaymen: 'Highwaymen eBay list', chairish: 'Chairish',
    events: 'Events calendar', dealers: 'Dealer', alerts: 'Email alerts', liveauctioneers: 'LiveAuctioneers',
    invaluable: 'Invaluable', hibid: 'HiBid', auctionzip: 'AuctionZip', proxibid: 'Proxibid', lotart: 'Lot-Art',
    '1stdibs': '1stDibs', artsy: 'Artsy', estatesales: 'EstateSales.net', bonanza: 'Bonanza', shopgoodwill: 'ShopGoodwill' };
  var STATES = { online: 'Read today', needs_key: 'Not set up yet', failed: 'Down today', blocked: 'Turned us away',
    layout_changed: 'Page changed, needs a fix', quiet: 'Unusually quiet', off: 'Off' };
  var PAGE = 24;          // paintings drawn at a time; "Show more" adds another batch
  var STALE_HOURS = 30;   // the sweep runs every morning, so older than this means it missed a day
  var STRIP = 5;          // deal cards in the strip at the top
  var ALL = '*';          // the key of the "All" town chip
  var FORT_PIERCE = { lat: 27.4467, lon: -80.3256, miles: 40 };  // where the Highwaymen started
  var SOON_DAYS = 7;      // a sale day this close, or an auction ending within 2 days, is "ending soon"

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
  function $(id) { return document.getElementById(id); }
  function money(amount) { return amount ? '$' + Number(amount).toLocaleString('en-US') : 'Ask'; }
  function safeUrl(url) { return /^(https:\/\/|img\/[0-9a-f]+\.jpg$)/.test(url || '') ? url : null; }
  function norm(text) { return (text || '').toLowerCase().replace(/[^a-z ]/g, ' ').replace(/\s+/g, ' ').trim(); }
  function has(item, flag) { return (item.flags || []).indexOf(flag) >= 0; }
  function isEvent(item) { return has(item, 'event'); }
  // new = first seen in today's sweep; a lane's first day ("backlog") was already for sale before we looked
  function isNew(item) { return item.status === 'live' && item.first_seen === state.status.today && !has(item, 'backlog'); }
  // still buyable: listed as live, and not an auction whose end time has passed since the sweep
  function isOpen(item) { return item.status === 'live' && !(item.auction_ends && new Date(item.auction_ends).getTime() < Date.now()); }
  function isDeal(item) { return isOpen(item) && (has(item, 'bargain') || has(item, 'under_market') || has(item, 'underbid')); }
  function inFlorida(item) { return item.state === 'fl'; }
  function hasSpot(item) { return typeof item.lat === 'number' && typeof item.lon === 'number'; }
  function sourceName(item) { return SOURCES[item.source] || String(item.source || ''); }
  function title(text) { return String(text || '').replace(/\b([a-z])/g, function (c) { return c.toUpperCase(); }); }
  function dateOf(iso) { var d = new Date(String(iso || '').slice(0, 10) + 'T12:00:00'); return isNaN(d) ? null : d; }
  function day(iso) { var d = dateOf(iso); return d ? d.toLocaleDateString([], { month: 'short', day: 'numeric' }) : ''; }
  function ago(iso) {
    var d = dateOf(iso);
    if (!d) return '';
    var days = Math.round((Date.now() - d.getTime()) / 864e5);
    return days < 1 ? 'today' : days < 14 ? days + ' day' + (days === 1 ? '' : 's') + ' ago' : days < 60 ? Math.round(days / 7) + ' weeks ago' : day(iso);
  }
  function endsWords(iso) {
    var when = new Date(iso);
    if (isNaN(when)) return '';
    var hours = (when.getTime() - Date.now()) / 36e5;
    if (hours < 0) return 'Ended';
    if (hours < 1) return 'Ends in under an hour';
    if (hours < 24) return 'Ends in ' + Math.round(hours) + ' hours';
    return 'Ends ' + when.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' });
  }
  function byKey(selector, key) { return document.querySelector(selector + '="' + (window.CSS && CSS.escape ? CSS.escape(key) : key) + '"]'); }
  function miles(a, b) {
    var r = Math.PI / 180, x = Math.sin(a.lat * r) * Math.sin(b.lat * r) + Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.cos((a.lon - b.lon) * r);
    return 3959 * Math.acos(Math.min(1, Math.max(-1, x)));
  }
  function nearFortPierce(item) { return hasSpot(item) && miles(item, FORT_PIERCE) <= FORT_PIERCE.miles; }
  // an auction ending within 2 days, or a sale day from today to a week out
  // today on this phone's clock: a sale day already past is never "coming up", however old the sweep is
  function todayISO() { var d = new Date(); return d.getFullYear() + '-' + ('0' + (d.getMonth() + 1)).slice(-2) + '-' + ('0' + d.getDate()).slice(-2); }
  function isSoon(item) {
    if (item.status !== 'live') return false;
    if (item.auction_ends) {
      var hours = (new Date(item.auction_ends).getTime() - Date.now()) / 36e5;
      return hours >= 0 && hours <= 48;
    }
    var date = dateOf(item.event_date), today = dateOf(todayISO());
    if (!date || !today) return false;
    var days = Math.round((date - today) / 864e5);
    return days >= 0 && days <= SOON_DAYS;
  }

  /* The town a listing is in, as a key for grouping, and as words to show. */
  var OUTSIDE = '~outside', UNKNOWN = '~unknown';
  function townOf(item) {
    if (item.state && item.state !== 'fl') return OUTSIDE;
    return norm(item.town) || UNKNOWN;
  }
  function placeName(key) { return key === OUTSIDE ? 'Outside Florida' : key === UNKNOWN ? 'Place not given' : title(key); }
  function whereWords(item) {
    var town = title(item.town), st = (item.state || '').toUpperCase();
    if (st && st !== 'FL') return town ? town + ', ' + st : 'Outside Florida';
    return town || (hasSpot(item) ? 'Florida' : 'Place not given');
  }

  var saved = {};
  try { saved = JSON.parse(localStorage.getItem('dads-list') || '{}') || {}; } catch (e) { saved = {}; }
  function keep() { try { localStorage.setItem('dads-list', JSON.stringify(saved)); } catch (e) { /* private browsing */ } }

  // pick: the paintings chosen on the map or in the town row, {ids, label}, or null for all of them
  var state = { status: null, listings: [], pick: null, age: null, wired: false, map: null, limit: PAGE };

  /* How old the sweep is, so a missed morning never passes for today's news. */
  function sweepAge(status) {
    var when = new Date(status.swept_at);
    if (isNaN(when)) return { when: null, stale: false, days: 0, short: String(status.today || '') };
    var hours = (Date.now() - when.getTime()) / 36e5;
    return { when: when, stale: hours > STALE_HOURS, days: Math.floor(hours / 24),
      short: when.toLocaleDateString([], { month: 'short', day: 'numeric' }) };
  }
  function newWord() { return state.age.stale ? 'New on ' + state.age.short : 'New today'; }

  /* ---------- what a painting costs, and how good a deal it is ---------- */
  function cost(item) {
    return item.price ? money(item.price) : item.current_bid ? 'Bid ' + money(item.current_bid)
      : item.estimate_low ? 'Est. ' + money(item.estimate_low) + (item.estimate_high ? '–' + money(item.estimate_high).slice(1) : '')
      : isEvent(item) ? 'See ad' : money(null);
  }
  function typicalOf(item) {
    if (isEvent(item)) return null;  // a sale day holds many paintings; one artist's usual price says nothing about it
    var value = item.value || (item.artist && state.status.values && state.status.values[item.artist]);
    var typical = value && (value.typical || value.value);
    return typical ? { amount: typical, asking: value.basis === 'asking', n: value.n } : null;
  }
  // percent under what the artist usually sells for, as a whole number, or 0
  function under(item) { return isDeal(item) && item.deal && item.deal < 1 ? Math.round((1 - item.deal) * 100) : 0; }
  function badgeWords(item) {
    if (!isDeal(item)) return '';
    if (has(item, 'underbid')) return 'Cheap auction';
    return under(item) ? under(item) + '% under' : 'Deal';
  }
  function dealSentence(item) {
    if (!isDeal(item)) return '';
    var typical = typicalOf(item);
    if (has(item, 'underbid') && typical) return 'Auction going cheap: bid ' + money(item.current_bid || 1) + ', usually ' + money(typical.amount) + '.';
    if (under(item) && typical) return under(item) + '% under what ' + (item.artist || 'this artist') + ' usually sells for (' + money(typical.amount) + ').';
    return '';
  }
  function whenWords(item) {
    return item.event_date ? 'Sale ' + day(item.event_date) : item.auction_ends ? endsWords(item.auction_ends)
      : item.posted ? 'Posted ' + ago(item.posted) : '';
  }
  function tags(item) {
    var out = [];
    if (item.status !== 'live') out.push('Gone');
    else if (isNew(item)) out.push(state.age.stale ? 'New ' + state.age.short : 'New');
    if (isEvent(item)) out.push('Auction or sale day');
    if (has(item, 'print')) out.push('Print');
    if (has(item, 'relisted')) out.push('Relisted');
    if (has(item, 'markdown')) out.push('Marked down');
    if (has(item, 'long_listed')) out.push('Open to offers?');
    var h = item.price_history || [];
    if (h.length > 1 && h[h.length - 1].price < h[h.length - 2].price) out.push('Price drop');
    return out;
  }
  function initials(item) {
    var name = isEvent(item) ? '' : item.artist || '';
    return name.split(/\s+/).filter(Boolean).map(function (w) { return w[0]; }).join('').slice(0, 2).toUpperCase() || '?';
  }

  /* A photo, or when there is none: the sale date for a sale day, the artist's initials for a painting. */
  function photo(item, cls) {
    var box = el('div', { class: cls + ' photo' }), image = safeUrl(item.image_url);
    function blank() {
      box.classList.add('none');
      var d = isEvent(item) && dateOf(item.event_date);
      box.appendChild(d ? el('span', { class: 'cal', 'aria-hidden': 'true' }, [
        el('span', { class: 'cal-m', text: d.toLocaleDateString([], { month: 'short' }) }),
        el('span', { class: 'cal-d', text: String(d.getDate()) })])
        : el('span', { class: 'ini', 'aria-hidden': 'true', text: initials(item) }));
    }
    if (image) {
      var img = el('img', { src: image, alt: '', loading: 'lazy', decoding: 'async', referrerpolicy: 'no-referrer' });
      img.addEventListener('error', function () { img.remove(); blank(); });
      box.appendChild(img);
    } else blank();
    return box;
  }

  /* ---------- the three numbers at the top: each one is also a filter ---------- */
  function drawToday(live) {
    var box = $('today');
    box.textContent = '';
    [{ n: live.filter(isNew).length, label: newWord(), set: { 'f-show': 'new' } },
      { n: live.filter(isDeal).length, label: 'Deals', set: { 'f-show': 'deals' }, hot: true },
      { n: live.filter(isSoon).length, label: 'Ending soon', set: { 'f-when': 'soon' } }]
      .forEach(function (fig) {
        var b = el('button', { type: 'button', class: 'fig' + (fig.hot && fig.n ? ' hot' : '') }, [
          el('span', { class: 'fig-n', text: String(fig.n) }), el('span', { class: 'fig-l', text: fig.label })]);
        b.addEventListener('click', function () { setFilters(fig.set, true); jump(); });
        box.appendChild(b);
      });
  }

  /* ---------- the strip of best deals ---------- */
  function bestDeals(live) {
    return live.filter(isDeal).sort(function (x, y) {
      return (has(y, 'underbid') - has(x, 'underbid')) || ((x.deal || 1) - (y.deal || 1));
    });
  }
  function drawStrip(live) {
    var deals = bestDeals(live), strip = $('strip');
    strip.textContent = '';
    $('deals-title').textContent = state.age.stale ? 'Best deals from ' + state.age.short : 'Best deals today';
    $('deals-note').textContent = deals.length ? 'Swipe for more' : '';
    if (!deals.length) {
      strip.appendChild(el('p', { class: 'empty', text: 'No deals in this sweep. ' + live.length + ' paintings are for sale below.' }));
      return;
    }
    deals.slice(0, STRIP).forEach(function (item) {
      var typical = typicalOf(item), when = whenWords(item);
      var card = el('button', { type: 'button', class: 'dcard', 'data-open': item.id, 'aria-haspopup': 'dialog' }, [
        photo(item, 'dcard-photo'),
        el('span', { class: 'dcard-body' }, [
          el('span', { class: 'dcard-artist', text: isEvent(item) ? 'Auction or sale' : item.artist || 'Artist not named' }),
          el('span', { class: 'dcard-price', text: cost(item) }),
          el('span', { class: 'dcard-deal', text: has(item, 'underbid') ? 'Auction going cheap'
            : under(item) + '% under usual' + (typical ? ' · usually ' + money(typical.amount) : '') }),
          when ? el('span', { class: 'dcard-when', text: when }) : null
        ])
      ]);
      card.addEventListener('click', function () { openSheet(item, card); });
      strip.appendChild(card);
    });
    {  // and a last card that opens every deal in the list
      var all = el('button', { type: 'button', class: 'dcard dcard-all' }, [
        el('span', { class: 'dcard-price', text: String(deals.length) }),
        el('span', { class: 'dcard-artist', text: deals.length === 1 ? 'deal in all. See it in the list' : 'deals in all. See them in the list' })]);
      all.addEventListener('click', function () { setFilters({ 'f-show': 'deals' }, true); jump(); });
      strip.appendChild(all);
    }
  }

  /* ---------- quick filters: shortcuts to the fields in "More filters" ---------- */
  var CHIPS = [
    { label: 'Deals', field: 'f-show', value: 'deals', count: isDeal },
    { label: 'Ending soon', field: 'f-when', value: 'soon', count: isSoon },
    { label: 'Under $1,000', field: 'f-price', value: '1000', count: function (i) { return i.price && i.price < 1000; } },
    { label: 'Near Fort Pierce', field: 'f-where', value: 'near', count: nearFortPierce },
    { label: 'Harold Newton', field: 'f-artist', value: 'Harold Newton', count: function (i) { return i.artist === 'Harold Newton'; } },
    { label: 'Dad\'s list', field: 'f-list', value: 'saved', count: function (i) { return !!saved[i.id]; }, all: true }
  ];
  function drawChips() {
    var box = $('chips'), live = state.listings.filter(function (i) { return i.status === 'live'; });
    var focusedChip = document.activeElement && document.activeElement.getAttribute('data-chip');
    box.textContent = '';
    CHIPS.forEach(function (chip, index) {
      if (chip.field === 'f-artist' && !state.listings.some(function (i) { return i.artist === chip.value; })) return;
      var on = $(chip.field).value === chip.value;
      var n = (chip.all ? state.listings : live).filter(chip.count).length;
      var b = el('button', { type: 'button', class: 'chip', 'data-chip': String(index), 'aria-pressed': on ? 'true' : 'false' },
        [chip.label, el('span', { class: 'chip-n', text: String(n) })]);
      b.addEventListener('click', function () {
        var set = {};
        set[chip.field] = $(chip.field).value === chip.value ? (chip.field === 'f-show' ? 'all' : '') : chip.value;
        setFilters(set, false);
      });
      box.appendChild(b);
    });
    var moreOn = filtersInUse() - CHIPS.filter(function (c) { return $(c.field).value === c.value; }).length;
    $('more-btn').textContent = moreOn > 0 ? 'Filters (' + moreOn + ')' : 'Filters';
    $('more-btn').setAttribute('aria-label', moreOn > 0 ? 'All filters, ' + moreOn + ' more in use' : 'All filters');
    if (focusedChip) { var back = byKey('#chips [data-chip', focusedChip); if (back) back.focus({ preventScroll: true }); }
    if (state.edges) state.edges();
  }
  function filtersInUse() {
    return ['f-artist', 'f-price', 'f-where', 'f-when', 'f-list'].filter(function (id) { return $(id).value; }).length +
      ($('f-show').value !== 'all' ? 1 : 0);
  }
  // set some fields, redraw, and frame the map on what is left; "only" clears the rest first
  function setFilters(values, only) {
    if (only) ['f-artist', 'f-price', 'f-where', 'f-when', 'f-list'].forEach(function (id) { $(id).value = ''; });
    if (only) $('f-show').value = 'all';
    Object.keys(values).forEach(function (id) { $(id).value = values[id]; });
    state.limit = PAGE; state.pick = null;
    draw();
    state.map.focus(null);
    if (!$('filters-sheet').open) reveal();
  }
  // after a filter changes far down the page, bring the count and "Clear filters" back under the sticky bar
  function reveal() {
    var head = document.querySelector('.listhead'), bar = $('chipbar').getBoundingClientRect().bottom;
    if (head.getBoundingClientRect().top < bar) window.scrollTo({ top: window.scrollY + head.getBoundingClientRect().top - bar - 12 });
  }
  function jump() {
    var head = document.querySelector('.listhead');
    window.scrollTo({ top: window.scrollY + head.getBoundingClientRect().top - $('chipbar').offsetHeight - 12 });
    $('list-title').focus({ preventScroll: true });
  }

  /* ---------- ticker across the top of the map: what's worth a look today ---------- */
  function drawTicker(status, live) {
    var age = state.age, items = [];
    items.push(age.stale ? { text: 'LAST SWEEP ' + age.short.toUpperCase() + ', ' + age.days + ' DAY' + (age.days === 1 ? '' : 'S') + ' AGO', hot: true }
      : { text: 'SWEEP COMPLETE' + (age.when ? ' ' + age.when.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }).toUpperCase() : '') });
    items.push({ text: live.filter(isNew).length + ' ' + newWord().toUpperCase(), hot: true });
    items.push({ text: live.length + ' FOR SALE' });
    bestDeals(live).slice(0, 6).forEach(function (i) {
      items.push({ text: (i.artist || 'DEAL').toUpperCase() + ' ' + cost(i).toUpperCase() + (under(i) ? ' · ' + under(i) + '% UNDER' : ''), hot: true });
    });
    live.filter(function (i) { return i.group === 'confirmed' && isNew(i) && !isDeal(i); }).slice(0, 6).forEach(function (i) {
      items.push({ text: 'NEW: ' + (isEvent(i) ? 'SALE DAY' : (i.artist || 'UNNAMED ARTIST').toUpperCase()) + (i.price ? ' ' + money(i.price) : '') +
        (i.town ? ' · ' + i.town.toUpperCase() : '') });
    });
    live.forEach(function (i) {
      var h = i.price_history || [];
      if (h.length > 1 && h[h.length - 1].date === status.today && h[h.length - 1].price < h[h.length - 2].price) {
        items.push({ text: 'PRICE DROP: ' + (i.artist || i.title).toUpperCase() + ' NOW ' + money(i.price), hot: true });
      }
    });
    live.filter(isSoon).slice(0, 4).forEach(function (i) {
      items.push({ text: (i.event_date ? 'SALE ' + day(i.event_date).toUpperCase() : endsWords(i.auction_ends).toUpperCase()) +
        (i.town ? ' · ' + i.town.toUpperCase() : '') });
    });
    $('ticker-text').textContent = items.map(function (i) { return i.text; }).join('. ') + '.';
    var run = $('ticker-run');
    run.textContent = '';
    // the items twice, so the loop has no gap
    [0, 1].forEach(function () {
      items.forEach(function (item) {
        run.appendChild(el('span', { class: 'tick-item' + (item.hot ? ' accent' : ''), text: item.text }));
        run.appendChild(el('span', { class: 'tick-sep', text: '◆' }));
      });
    });
    run.style.animationDuration = Math.max(20, Math.round(run.scrollWidth / 2 / 55)) + 's';
  }

  /* ---------- "About this sweep", in the footer: the sweep's own numbers and each source's health ---------- */
  function drawAbout(status) {
    var c = status.counts || {}, sources = status.sources || {}, box = $('about');
    box.textContent = '';
    var kept = c.kept != null ? c.kept : (c.confirmed || 0) + (c.maybe || 0);
    box.appendChild(el('p', { text: 'Read ' + (c.read || 0) + ' listings and kept ' + kept + '. Set aside ' + (c.tossed || 0) +
      ' that weren\'t Highwaymen paintings' + (c.dupes ? ' and ' + c.dupes + ' repeat posts' : '') + '.' }));
    var list = el('ul', { class: 'sources' });
    Object.keys(sources).forEach(function (name) {
      var st = sources[name].state;
      if (st === 'off') return;
      list.appendChild(el('li', { class: st === 'online' ? '' : 'off' }, [
        el('span', { text: SOURCES[name] || name }), el('span', { class: 'src-state', text: STATES[st] || String(st) })]));
    });
    box.appendChild(list);
  }

  /* ---------- map and the row of towns under it ---------- */
  function picked() { return state.pick ? state.pick.ids : []; }
  function pick(ids, label) {
    var now = picked();
    var same = now.length === ids.length && ids.every(function (id) { return now.indexOf(id) >= 0; });
    state.pick = same ? null : { ids: ids.slice(), label: label };
    draw();
    state.map.focus(state.pick ? state.pick.ids : null);
  }
  function showAll() { state.pick = null; draw(); state.map.focus(null); }
  function townChip(key, label, items, fresh) {
    var ids = items.map(function (i) { return i.id; });
    var pressed = key === ALL ? !state.pick : ids.some(function (id) { return picked().indexOf(id) >= 0; });
    var button = el('button', { class: 'chip town', type: 'button', 'data-key': key, 'aria-pressed': pressed ? 'true' : 'false' }, [
      label, fresh ? el('span', { class: 'new-dot', 'aria-hidden': 'true' }) : null, fresh ? el('span', { class: 'sr', text: ', new' }) : null,
      el('span', { class: 'chip-n', text: String(items.length) })]);
    button.addEventListener('click', function () { if (key === ALL) showAll(); else pick(ids, placeName(key)); });
    return button;
  }
  function drawMap(pool) {
    state.map.draw(pool.filter(hasSpot).map(function (item) {
      return { id: item.id, lat: item.lat, lon: item.lon, town: title(item.town), fl: inFlorida(item),
        fresh: isNew(item), approx: item.geo === 'region' || item.geo === 'area' };
    }), picked());

    var byTown = {};
    pool.forEach(function (item) {
      var key = townOf(item);
      if (key === UNKNOWN) return;  // no place to tap; these stay in the list under "All"
      byTown[key] = byTown[key] || { key: key, items: [], fresh: false };
      byTown[key].items.push(item);
      if (isNew(item)) byTown[key].fresh = true;
    });
    // Florida towns, most paintings first, then everywhere else
    var towns = Object.keys(byTown).map(function (key) { return byTown[key]; }).sort(function (a, b) {
      return (a.key === OUTSIDE) - (b.key === OUTSIDE) || b.items.length - a.items.length || (a.key < b.key ? -1 : 1);
    });
    var row = $('towns');
    row.textContent = '';
    row.appendChild(townChip(ALL, 'All', pool, false));
    towns.forEach(function (town) { row.appendChild(townChip(town.key, placeName(town.key), town.items, town.fresh)); });
    var on = state.pick && row.querySelector('[aria-pressed="true"]');
    if (on) row.scrollLeft = on.offsetLeft - (row.clientWidth - on.offsetWidth) / 2;
  }

  /* ---------- the grid: small cards, details on tap ---------- */
  // where it is, or when the listing doesn't say, where it's listed
  function cardPlace(item) { var w = whereWords(item); return w === 'Place not given' ? 'On ' + sourceName(item) : w; }
  function sourceLink(item) { return item.source === 'dealers' ? 'Open on the dealer\'s site' : 'Open on ' + sourceName(item); }
  function fromWords(item) {
    if (item.source === 'dealers') return item.seller ? item.seller + ' (dealer)' : 'A Highwaymen dealer';
    return sourceName(item) + (item.seller ? ', ' + item.seller : '');
  }
  function card(item) {
    var gone = item.status !== 'live', badge = badgeWords(item), fresh = isNew(item);
    var name = isEvent(item) ? 'Auction or sale' : item.artist || 'Artist not named';
    var starName = isEvent(item) ? 'the sale on ' + day(item.event_date) : name;
    var pic = photo(item, 'card-photo');
    if (badge) pic.appendChild(el('span', { class: 'badge', text: badge }));
    var newText = state.age.stale ? 'New ' + state.age.short : 'New';
    if (fresh) pic.appendChild(el('span', { class: 'badge new', text: newText }));
    var open = el('button', { type: 'button', class: 'card-open', 'data-open': item.id, 'aria-haspopup': 'dialog' }, [
      pic,
      el('span', { class: 'card-artist', text: name }),
      el('span', { class: 'card-price', text: cost(item) }),
      el('span', { class: 'card-meta', text: gone ? 'Gone' : isEvent(item) && item.event_date ? 'Sale ' + day(item.event_date) + ' · ' + whereWords(item) : cardPlace(item) })
    ]);
    var when = isEvent(item) ? whenWords(item) : item.auction_ends ? endsWords(item.auction_ends) : '';
    open.setAttribute('aria-label', name + ', ' + cost(item) + (badge ? ', ' + badge : '') + (fresh ? ', ' + newText.toLowerCase() : '') +
      (gone ? ', gone' : '') + (when ? ', ' + when : '') + ', ' + cardPlace(item) + '. Show details');
    open.addEventListener('click', function () { openSheet(item, open); });
    var node = el('article', { class: 'card' + (gone ? ' gone' : '') + (badge ? ' hot' : '') }, [open, star(item, starName)]);
    return node;
  }
  function star(item, name) {
    var b = el('button', { type: 'button', class: 'star', 'data-save': item.id });
    paintStar(b, item, name);
    b.addEventListener('click', function () { toggleSave(item); });
    return b;
  }
  function paintStar(b, item, name) {
    var on = !!saved[item.id];
    name = name || (isEvent(item) ? 'the sale on ' + day(item.event_date) : item.artist || 'this painting');
    b.setAttribute('aria-pressed', on ? 'true' : 'false');
    b.setAttribute('aria-label', 'Save ' + name + ', ' + cost(item) + ', ' + cardPlace(item) + ', for Dad');
    b.textContent = on ? '★' : '☆';
  }
  function toggleSave(item) {
    if (saved[item.id]) delete saved[item.id]; else saved[item.id] = 1;
    keep();
    // on Dad's list the grid changes; elsewhere only the stars and the sheet's button do
    if ($('f-list').value === 'saved' && !$('sheet').open) draw();
    else {
      document.querySelectorAll('[data-save]').forEach(function (b) {
        if (b.getAttribute('data-save') === item.id) paintStar(b, item);
      });
      drawChips();
    }
    var sheetSave = document.querySelector('#sheet .sheet-save');
    if (sheetSave) paintSheetSave(sheetSave, item);
  }

  /* ---------- the details sheet ---------- */
  var opener = null;
  function paintSheetSave(b, item) {
    var on = !!saved[item.id];
    b.setAttribute('aria-pressed', on ? 'true' : 'false');
    b.textContent = on ? '★ On Dad\'s list' : '☆ Save for Dad';
  }
  function openSheet(item, from) {
    var sheet = $('sheet'), url = safeUrl(item.url), typical = typicalOf(item), deal = dealSentence(item), when = whenWords(item);
    opener = from || null;
    sheet.textContent = '';
    var close = el('button', { type: 'button', class: 'sheet-close', 'aria-label': 'Close details', text: '✕' });
    close.addEventListener('click', function () { sheet.close(); });
    var save = el('button', { type: 'button', class: 'btn sheet-save' });
    paintSheetSave(save, item);
    save.addEventListener('click', function () { toggleSave(item); });
    var facts = el('dl', { class: 'facts' });
    function fact(label, value) { if (value) { facts.appendChild(el('dt', { text: label })); facts.appendChild(el('dd', { text: value })); } }
    fact('Usually', typical ? money(typical.amount) + (typical.asking ? ' asking, from ' + (typical.n || 'a few') + ' seen' : ' at auction') : '');
    fact('Where', whereWords(item));
    fact('From', fromWords(item));
    fact('When', when);
    var t = tags(item);
    sheet.appendChild(el('div', { class: 'sheet-in' }, [
      close,
      photo(item, 'sheet-photo'),
      el('div', { class: 'sheet-body' }, [
        el('p', { class: 'sheet-artist', text: isEvent(item) ? 'Auction or sale day' : item.artist || 'Artist not named' }),
        el('h2', { id: 'sheet-title', class: 'sheet-title', text: item.title }),
        el('p', { class: 'sheet-price', text: cost(item) }),
        deal ? el('p', { class: 'sheet-deal', text: deal }) : null,
        t.length ? el('ul', { class: 'tags' }, t.map(function (x) { return el('li', { text: x }); })) : null,
        facts,
        el('div', { class: 'sheet-actions' }, [
          url ? el('a', { class: 'btn primary', href: url, target: '_blank', rel: 'noopener noreferrer', text: sourceLink(item) }) : null,
          save])
      ])
    ]));
    if (sheet.showModal) sheet.showModal(); else sheet.setAttribute('open', '');
    close.focus();
  }
  function wireSheet() {
    var sheet = $('sheet');
    // a tap on the dimmed page around the sheet closes it
    sheet.addEventListener('click', function (event) { if (event.target === sheet) sheet.close(); });
    sheet.addEventListener('close', function () {
      var id = opener && opener.getAttribute('data-open'), where = opener && opener.closest('#strip') ? '#strip' : '#grid';
      if ($('f-list').value === 'saved') draw();
      // back to the card that opened it, in the same place; if it left Dad's list, to the list's heading
      var back = opener && document.body.contains(opener) ? opener : id && byKey(where + ' [data-open', id) || $('list-title');
      back.focus({ preventScroll: true });
    });
  }

  /* ---------- sale days coming up: auctions and estate sales with a date ---------- */
  function drawSaleDays(pool) {
    var box = $('saledays');
    box.textContent = '';
    var today = todayISO(), groups = {};
    pool.forEach(function (item) {
      var date = String(item.event_date || '').slice(0, 10);
      if (!date || date < today) return;
      var key = date + '|' + (item.seller || item.town || '');
      groups[key] = groups[key] || { date: date, who: item.seller || '', where: whereWords(item), items: [] };
      groups[key].items.push(item);
    });
    var rows = Object.keys(groups).sort().slice(0, 6).map(function (key) { return groups[key]; });
    box.hidden = !rows.length;
    if (!rows.length) return;
    box.appendChild(el('p', { class: 'note', text: 'Coming up: auctions, sales and shows' }));
    var row = el('div', { class: 'row-scroll' });
    rows.forEach(function (g) {
      var label = day(g.date) + ' · ' + (g.who ? g.who + ', ' : '') + g.where;
      var ids = g.items.map(function (i) { return i.id; });
      var b = el('button', { class: 'chip town', type: 'button', 'data-key': 'sale:' + g.date + g.who,
        'aria-pressed': ids.some(function (id) { return picked().indexOf(id) >= 0; }) ? 'true' : 'false' },
        [label, el('span', { class: 'chip-n', text: String(g.items.length) })]);
      b.addEventListener('click', function () { pick(ids, label); });
      row.appendChild(b);
    });
    box.appendChild(row);
  }

  /* ---------- one pass over everything that depends on the filters ---------- */
  function draw() {
    // the buttons are rebuilt below, so remember which one had focus and give it back after
    var focused = document.activeElement || {};
    var attr = function (name) { return focused.getAttribute && focused.getAttribute(name); };
    var focusTown = attr('data-key'), focusSave = attr('data-save'), focusOpen = attr('data-open');
    var fromClear = focused.id === 'clear-pick', fromMore = attr('data-more');
    var before = fromMore ? document.querySelectorAll('#grid .card').length : 0;

    var artist = $('f-artist').value, max = Number($('f-price').value) || 0, where = $('f-where').value;
    var when = $('f-when').value, show = $('f-show').value, list = $('f-list').value;
    var live = state.listings.filter(function (i) { return i.status === 'live'; });
    var base = list === 'saved' ? state.listings.filter(function (i) { return saved[i.id]; }) : live;
    var pool = base.filter(function (item) {
      if (artist && item.artist !== artist) return false;
      if (max && !(item.price && item.price < max)) return false;
      if (where === 'fl' && !inFlorida(item)) return false;
      if (where === 'near' && !nearFortPierce(item)) return false;
      if (when === 'soon' && !isSoon(item)) return false;
      if (show === 'new' && !isNew(item)) return false;
      if (show === 'originals' && has(item, 'print')) return false;
      if (show === 'deals' && !isDeal(item)) return false;
      return true;
    });
    // deals first when asked for them; sale days and endings in date order when that is the question
    if (show === 'deals') pool = bestDeals(pool).concat(pool.filter(function (i) { return !isDeal(i); }));
    else if (when === 'soon') pool.sort(function (x, y) { return String(x.auction_ends || x.event_date).localeCompare(String(y.auction_ends || y.event_date)); });
    // a pick that no longer has anything in it is dropped
    if (state.pick && !pool.some(function (item) { return picked().indexOf(item.id) >= 0; })) state.pick = null;

    drawChips();
    drawMap(pool);
    var shown = pool.filter(function (item) { return !state.pick || picked().indexOf(item.id) >= 0; });

    $('filters-done').textContent = 'Show ' + shown.length + (shown.length === 1 ? ' painting' : ' paintings');
    var hint = $('map-hint');
    hint.textContent = '';
    if (!pool.length) hint.textContent = 'Nothing to map';
    else if (state.pick) hint.appendChild(el('a', { class: 'linkish', href: '#list-title', text: shown.length + ' showing below' }));
    else hint.textContent = 'Tap a pin or a town';

    var note = $('list-note');
    note.textContent = '';
    note.appendChild(document.createTextNode(shown.length + (shown.length === 1 ? ' painting' : ' paintings') + (state.pick ? ' in ' + state.pick.label : '')));
    if (state.pick) {
      var clear = el('button', { class: 'linkish', id: 'clear-pick', type: 'button', text: 'Show all' });
      clear.addEventListener('click', showAll);
      note.appendChild(clear);
    } else if (filtersInUse()) {
      var reset = el('button', { class: 'linkish', id: 'clear-pick', type: 'button', text: 'Clear filters' });
      reset.addEventListener('click', function () { setFilters({}, true); });
      note.appendChild(reset);
    }

    var grid = $('grid');
    grid.textContent = '';
    var confirmed = shown.filter(function (i) { return i.group === 'confirmed'; });
    var maybe = shown.filter(function (i) { return i.group !== 'confirmed'; });
    drawSaleDays(pool);
    // a town or pin pick shows all of its paintings; otherwise draw a batch at a time
    var limit = state.pick ? Infinity : state.limit;
    confirmed.slice(0, limit).forEach(function (item) { grid.appendChild(card(item)); });
    if (confirmed.length > limit) {
      var left = confirmed.length - limit;
      var more = el('button', { class: 'btn more', type: 'button', 'data-more': '1',
        text: 'Show ' + Math.min(PAGE, left) + ' more (' + left + ' left)' });
      more.addEventListener('click', function () { state.limit += PAGE; draw(); });
      grid.appendChild(more);
    }
    if (!shown.length) {
      var nSaved = Object.keys(saved).length, text;
      if (list === 'saved' && !nSaved) text = 'Nothing saved yet. Tap the star on a painting to keep it here.';
      else if (list === 'saved') text = nSaved + ' saved, but none match these filters.';
      else if (!live.length) text = 'Nothing for sale in this sweep.';
      else text = 'No paintings match. Clear a filter to see more.';
      grid.appendChild(el('p', { class: 'empty wide', text: text }));
    }
    if (maybe.length && confirmed.length <= limit) {
      grid.appendChild(el('p', { class: 'section', text: 'Maybe: loose matches, not confirmed' }));
      maybe.forEach(function (item) { grid.appendChild(card(item)); });
    }

    var back = null;
    if (fromClear) back = $('list-title');
    else if (focusTown != null) back = byKey('[data-key', focusTown) || byKey('#towns [data-key', ALL);
    else if (focusSave) back = byKey('#grid [data-save', focusSave) || $('list-title');
    else if (focusOpen && !$('sheet').open) back = byKey('#grid [data-open', focusOpen) || $('list-title');
    else if (fromMore) back = document.querySelectorAll('#grid .card-open')[before] || byKey('#grid [data-more', '1');
    if (back) back.focus({ preventScroll: true });
  }

  function start(status, data) {
    state.status = status; state.listings = data.listings || []; state.age = sweepAge(status);
    var age = state.age, when = age.when;
    var stamp = when ? when.toLocaleString([], { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : status.today;
    $('swept').textContent = age.stale ? 'Last sweep ' + stamp + ', ' + age.days + ' day' + (age.days === 1 ? '' : 's') + ' old' : 'Swept ' + stamp;
    if (!state.map) {
      state.map = window.HWMap($('map-frame'), function (ids, towns) {
        pick(ids, towns.length ? towns.join(' + ') : 'the picked spot');
      });
    }
    var live = state.listings.filter(function (i) { return i.status === 'live'; });
    $('chipbar').hidden = false;
    document.querySelector('.deals').hidden = false;
    $('today').hidden = false;
    drawToday(live);
    drawStrip(live);
    drawTicker(status, live);
    drawAbout(status);
    var artists = {};
    state.listings.forEach(function (i) { if (i.artist) artists[i.artist] = 1; });
    var select = $('f-artist');
    while (select.options.length > 1) select.remove(1);
    Object.keys(artists).sort().forEach(function (name) { select.appendChild(el('option', { value: name, text: name })); });
    if (!state.wired) {
      state.wired = true;
      $('filters').addEventListener('change', function () { state.limit = PAGE; state.pick = null; draw(); state.map.focus(null); });
      $('filters').addEventListener('submit', function () { /* method="dialog": the button closes the sheet */ });
      var fsheet = $('filters-sheet');
      $('f-reset').addEventListener('click', function () { setFilters({}, true); });
      $('more-btn').addEventListener('click', function () { if (fsheet.showModal) fsheet.showModal(); else fsheet.setAttribute('open', ''); });
      $('filters-close').addEventListener('click', function () { fsheet.close(); });
      fsheet.addEventListener('click', function (event) { if (event.target === fsheet) fsheet.close(); });
      fsheet.addEventListener('close', function () { reveal(); $('more-btn').focus({ preventScroll: true }); });
      wireSheet();
      // fade the chip row's edge only where more chips are hidden
      var row = $('chips'), edges = function () {
        row.classList.toggle('more-left', row.scrollLeft > 4);
        row.classList.toggle('more-right', row.scrollLeft + row.clientWidth < row.scrollWidth - 4);
      };
      row.addEventListener('scroll', edges, { passive: true });
      window.addEventListener('resize', edges);
      state.edges = edges;
    }
    draw();
  }

  /* No data: say why, and offer another try when it was the connection rather than a sweep that never ran. */
  function failed(neverRan) {
    $('swept').textContent = neverRan ? 'The morning sweep has not run yet' : 'Could not load the sweep';
    $('ticker-text').textContent = neverRan ? 'Waiting for the first sweep.' : 'Could not load the sweep.';
    var run = $('ticker-run');
    run.textContent = '';
    run.appendChild(el('span', { class: 'tick-item', text: neverRan ? 'WAITING FOR THE FIRST SWEEP' : 'COULD NOT LOAD THE SWEEP' }));
    $('map-hint').textContent = 'Nothing to map';
    $('chipbar').hidden = true;
    document.querySelector('.deals').hidden = true;
    $('today').hidden = true;
    var grid = $('grid');
    grid.textContent = '';
    var kids = [el('p', { class: 'empty', text: neverRan ? 'No data yet. The first morning sweep fills this page.' : 'Couldn\'t load the sweep. Check the connection and try again.' })];
    if (!neverRan) {
      var again = el('button', { class: 'btn', type: 'button', text: 'Try again' });
      again.addEventListener('click', function () { again.disabled = true; again.textContent = 'Loading…'; load(); });
      kids.push(again);
    }
    grid.appendChild(el('div', { class: 'wide' }, kids));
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
