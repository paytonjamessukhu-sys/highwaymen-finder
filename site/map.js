/* The map: real OpenStreetMap data (vector tiles from OpenFreeMap, free and keyless), drawn in the page's
   own dark, dotted style, with a pin for every painting. Pins arrive as {id, lat, lon, town, fl, fresh, approx}.
   Without WebGL it falls back to a hand-drawn dotted outline of Florida with the same pins.

   HWMap(frame, onPick) -> { draw(pins, pickedIds), focus(ids or null) }
   onPick(ids, towns) is called when a pin is tapped. */
(function () {
  'use strict';

  var FLORIDA = [[-87.7, 24.4], [-79.8, 31.1]];
  var TILES = window.HW_TILES || {
    url: 'https://tiles.openfreemap.org/planet',
    glyphs: 'https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf',
    maxview: 16
  };
  var ATTRIBUTION = '<a href="https://openfreemap.org" target="_blank" rel="noopener">OpenFreeMap</a> ' +
    '<a href="https://www.openmaptiles.org/" target="_blank" rel="noopener">© OpenMapTiles</a> ' +
    'Data from <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">© OpenStreetMap contributors</a>';
  var GROUP_PX = 40; // pins closer than this on screen share one marker
  var calm = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;

  function unique(list) { return list.filter(function (v, i) { return v && list.indexOf(v) === i; }); }
  function townsOf(pins) { return unique(pins.map(function (p) { return p.town; })); }
  function describe(pins) {
    var n = pins.length, towns = townsOf(pins);
    return (towns.length ? towns.join(', ') : 'Town not given') + ': ' + n + (n === 1 ? ' painting' : ' paintings') +
      (pins.some(function (p) { return p.fresh; }) ? ', new' : '') +
      (pins.every(function (p) { return p.approx; }) ? ', place approximate' : '');
  }

  function canDrawGL() {
    if (!window.maplibregl) return false;
    try {
      var c = document.createElement('canvas');
      return !!(c.getContext('webgl2') || c.getContext('webgl'));
    } catch (e) { return false; }
  }

  /* ---------- the real map ---------- */
  function style() {
    var source = TILES.tiles
      ? { type: 'vector', tiles: TILES.tiles, maxzoom: TILES.maxzoom, bounds: TILES.bounds, attribution: ATTRIBUTION }
      : { type: 'vector', url: TILES.url, attribution: ATTRIBUTION };
    var ink = '#efe9e2', dim = '#6b645f';
    function label(small, big) {
      return {
        'text-field': ['upcase', ['coalesce', ['get', 'name:en'], ['get', 'name_en'], ['get', 'name']]],
        'text-font': [TILES.font || 'Noto Sans Regular'], 'text-size': ['interpolate', ['linear'], ['zoom'], 6, small, 12, big],
        'text-letter-spacing': 0.14, 'text-max-width': 8,
        // set just under the place, so a pin dropped on a town never hides its name
        'text-anchor': 'top', 'text-offset': [0, 2.8]
      };
    }
    var labelPaint = { 'text-color': '#a39b95', 'text-halo-color': '#120e0d', 'text-halo-width': 1.4 };
    var dotted = { 'line-cap': 'round', 'line-join': 'round' };
    return {
      version: 8, glyphs: TILES.glyphs, sources: { omt: source },
      layers: [
        // land is a field of faint dots, like the rest of the page
        { id: 'land', type: 'background', paint: { 'background-pattern': 'dots' } },
        { id: 'water', type: 'fill', source: 'omt', 'source-layer': 'water', paint: { 'fill-color': '#090707' } },
        { id: 'river', type: 'line', source: 'omt', 'source-layer': 'waterway', minzoom: 8,
          filter: ['==', ['get', 'class'], 'river'], paint: { 'line-color': '#0c0a0a', 'line-width': 1.2 } },
        // the coast drawn as a row of white dots
        { id: 'coast', type: 'line', source: 'omt', 'source-layer': 'water', filter: ['==', ['get', 'class'], 'ocean'],
          layout: dotted, paint: { 'line-color': ink, 'line-opacity': ['interpolate', ['linear'], ['zoom'], 4, 0.75, 11, 0.45],
            'line-width': ['interpolate', ['linear'], ['zoom'], 4, 1.6, 11, 2.4], 'line-dasharray': [0.1, 2.4] } },
        { id: 'lake-edge', type: 'line', source: 'omt', 'source-layer': 'water', maxzoom: 9,
          filter: ['==', ['get', 'class'], 'lake'], layout: dotted,
          paint: { 'line-color': ink, 'line-opacity': 0.35, 'line-width': 1.4, 'line-dasharray': [0.1, 2.4] } },
        { id: 'state-line', type: 'line', source: 'omt', 'source-layer': 'boundary',
          filter: ['all', ['==', ['get', 'admin_level'], 4], ['!=', ['get', 'maritime'], 1]], layout: dotted,
          paint: { 'line-color': dim, 'line-width': 1.4, 'line-dasharray': [0.1, 2.2] } },
        { id: 'roads-minor', type: 'line', source: 'omt', 'source-layer': 'transportation', minzoom: 9,
          filter: ['match', ['get', 'class'], ['primary', 'secondary'], true, false],
          paint: { 'line-color': '#2b2527', 'line-width': ['interpolate', ['linear'], ['zoom'], 9, 0.4, 14, 2] } },
        { id: 'roads', type: 'line', source: 'omt', 'source-layer': 'transportation',
          filter: ['match', ['get', 'class'], ['motorway', 'trunk'], true, false],
          paint: { 'line-color': '#3d3432', 'line-width': ['interpolate', ['linear'], ['zoom'], 5, 0.4, 10, 1.4, 14, 3] } },
        { id: 'villages', type: 'symbol', source: 'omt', 'source-layer': 'place', minzoom: 10,
          filter: ['==', ['get', 'class'], 'village'], layout: label(9, 12), paint: labelPaint },
        { id: 'towns', type: 'symbol', source: 'omt', 'source-layer': 'place', minzoom: 7,
          filter: ['==', ['get', 'class'], 'town'], layout: label(10, 13), paint: labelPaint },
        { id: 'cities', type: 'symbol', source: 'omt', 'source-layer': 'place',
          filter: ['==', ['get', 'class'], 'city'], layout: label(11, 15), paint: labelPaint }
      ]
    };
  }

  function dots() {
    var r = 2, size = 9 * r, canvas = document.createElement('canvas');
    canvas.width = canvas.height = size;
    var g = canvas.getContext('2d');
    g.fillStyle = '#221f21'; g.fillRect(0, 0, size, size);
    g.fillStyle = '#3d383a'; g.beginPath(); g.arc(size / 2, size / 2, 1.3 * r, 0, Math.PI * 2); g.fill();
    return { image: g.getImageData(0, 0, size, size), pixelRatio: r };
  }

  /* Packed tiles: a copy of the map carried as JSON files ({"b64": tile bytes}) by a host that serves no
     binary tile files (the claude.ai phone preview). URLs look like packed://tiles/5/8/13.json. */
  function packed(params) {
    return packedJSON(params.url.replace('packed://', '')).then(function (tile) {
      var text = atob(tile.b64), bytes = new Uint8Array(text.length);
      for (var i = 0; i < text.length; i++) bytes[i] = text.charCodeAt(i);
      return { data: bytes.buffer };
    });
  }
  /* The closest zoom's tiles may come grouped, 16 to a file (TILES.grouped: that zoom), so the copy stays
     within a host's file limit: tiles/9/37/52.json is read from tiles/9/g/9_13.json under the key "37/52". */
  var groups = {};
  function packedJSON(path) {
    var m = TILES.grouped && path.match(/^tiles\/(\d+)\/(\d+)\/(\d+)\.json$/);
    if (m && Number(m[1]) === TILES.grouped) {
      var file = 'tiles/' + m[1] + '/g/' + (m[2] >> 2) + '_' + (m[3] >> 2) + '.json';
      groups[file] = groups[file] || getJSON(file);
      return groups[file].then(function (group) {
        if (!group[m[2] + '/' + m[3]]) throw new Error('tile missing');
        return group[m[2] + '/' + m[3]];
      });
    }
    return getJSON(path);
  }
  function getJSON(path) {
    return fetch(TILES.base + path).then(function (reply) {
      if (!reply.ok) throw new Error('tile ' + reply.status);
      return reply.json();
    });
  }

  function glMap(frame, onPick, onFail) {
    if (TILES.base && maplibregl.addProtocol) maplibregl.addProtocol('packed', packed);
    var box = frame.querySelector('.map');
    var map = new maplibregl.Map({
      // open on Florida itself, so no frame ever shows Georgia and Alabama with the peninsula cut off
      container: box, style: style(), bounds: FLORIDA, fitBoundsOptions: { padding: 10 },
      minZoom: 3, maxZoom: TILES.maxview || 16, attributionControl: false, cooperativeGestures: true,
      dragRotate: false, pitchWithRotate: false, touchPitch: false, fadeDuration: 150
    });
    map.touchZoomRotate.disableRotation();
    map.keyboard.disableRotation();
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right');
    map.addControl(new maplibregl.AttributionControl({ compact: false }), 'bottom-right');
    // if the map's own style can't load (not just one tile), give up on it and draw the outline instead
    var loaded = false;
    map.on('error', function (event) {
      if (loaded || event.sourceId || event.tile) return;
      loaded = true;
      try { map.remove(); } catch (e) { /* already gone */ }
      box.textContent = '';
      onFail();
    });
    map.on('styleimagemissing', function (event) {
      if (event.id === 'dots' && !map.hasImage('dots')) { var d = dots(); map.addImage('dots', d.image, { pixelRatio: d.pixelRatio }); }
    });

    var pins = [], picked = [], markers = {}, ready = false, firstDrop = true, pending = null;

    function padding() {
      var w = box.clientWidth, h = box.clientHeight;
      var credit = box.querySelector('.maplibregl-ctrl-attrib');  // keep pins clear of the map credit line
      return { top: Math.min(60, h * 0.12), bottom: Math.min(60, h * 0.12) + (credit ? credit.offsetHeight : 0),
        left: Math.min(50, w * 0.1), right: Math.min(70, w * 0.14) };
    }
    // the view that frames every pin in Florida (a stray pin in another state doesn't zoom out the map)
    function home() {
      var here = pins.filter(function (p) { return p.fl !== false; });
      if (!here.length) return FLORIDA;
      var b = new maplibregl.LngLatBounds();
      here.forEach(function (p) { b.extend([p.lon, p.lat]); });
      return b;
    }
    function move(bounds, maxZoom, ms) {
      map.fitBounds(bounds, { padding: padding(), maxZoom: maxZoom, duration: calm ? 0 : ms, curve: 1.42, essential: false });
    }

    function paint(entry) {
      var on = entry.pins.some(function (p) { return picked.indexOf(p.id) >= 0; });
      // toggle only our own classes: MapLibre keeps its positioning classes on the same element
      entry.el.classList.add('pin');
      entry.el.classList.toggle('fresh', entry.pins.some(function (p) { return p.fresh; }));
      entry.el.classList.toggle('approx', entry.pins.every(function (p) { return p.approx; }));
      entry.el.classList.toggle('on', on);
      entry.el.setAttribute('aria-pressed', on ? 'true' : 'false');
    }

    function makeMarker(group, ids, order) {
      var n = group.length, size = 24 + Math.min(n, 6) * 3;
      var button = document.createElement('button');
      button.type = 'button';
      button.style.setProperty('--s', size + 'px');
      var dot = document.createElement('span');
      dot.className = 'pin-dot';
      dot.textContent = String(n);
      dot.style.animationDelay = (firstDrop && !calm ? 0.12 * order : 0) + 's';
      button.appendChild(dot);
      button.setAttribute('aria-label', describe(group));
      button.title = describe(group);
      button.addEventListener('click', function (event) { event.stopPropagation(); onPick(ids, townsOf(group)); });
      var marker = new maplibregl.Marker({ element: button, anchor: 'center' });
      return { marker: marker, el: button, pins: group };
    }

    // group pins that sit close together on screen, then add, keep or remove markers to match
    function regroup() {
      if (!ready) return;
      var groups = [];
      pins.forEach(function (p) {
        var at = map.project([p.lon, p.lat]);
        for (var i = 0; i < groups.length; i++) {
          if (Math.hypot(groups[i].x - at.x, groups[i].y - at.y) < GROUP_PX) { groups[i].pins.push(p); return; }
        }
        groups.push({ x: at.x, y: at.y, pins: [p] });
      });
      // west to east, so the pins drop in as a sweep across the state
      groups.sort(function (a, b) { return a.x - b.x; });
      var next = {};
      groups.forEach(function (g, order) {
        var ids = g.pins.map(function (p) { return p.id; }).sort();
        var key = ids.join('|');
        var entry = markers[key] || makeMarker(g.pins, ids, order);
        var lat = 0, lon = 0;
        g.pins.forEach(function (p) { lat += p.lat; lon += p.lon; });
        entry.marker.setLngLat([lon / g.pins.length, lat / g.pins.length]);
        if (!markers[key]) entry.marker.addTo(map);
        entry.pins = g.pins;
        paint(entry);
        next[key] = entry;
      });
      // a pin that had keyboard focus and is about to be replaced hands focus to the new pin holding its paintings
      var had = null;
      Object.keys(markers).forEach(function (key) { if (!next[key] && markers[key].el === document.activeElement) had = markers[key].pins; });
      if (had) {
        var heir = Object.keys(next).map(function (k) { return next[k]; }).filter(function (e) {
          return e.pins.some(function (p) { return had.some(function (q) { return q.id === p.id; }); });
        })[0];
        if (heir) heir.el.focus({ preventScroll: true });
      }
      Object.keys(markers).forEach(function (key) { if (!next[key]) markers[key].marker.remove(); });
      markers = next;
      firstDrop = false;
    }

    map.on('load', function () {
      loaded = true;
      // a town tapped while the opening shot was still flying is shown once it lands
      var start = function () { ready = true; regroup(); map.on('zoomend', regroup); if (pending) { var ids = pending; pending = null; api.focus(ids); } };
      if (calm) { map.fitBounds(home(), { padding: padding(), maxZoom: 9, duration: 0 }); start(); return; }
      // the opening shot: from the whole state in to where the paintings are, then the pins drop in
      map.once('moveend', start);
      move(home(), 9, 1600);
    });
    var resize = window.ResizeObserver ? new ResizeObserver(function () { map.resize(); regroup(); }) : null;
    if (resize) resize.observe(box);

    var api = {
      draw: function (list, pickedIds) {
        pins = list.slice().sort(function (a, b) { return a.lon - b.lon || a.lat - b.lat; });
        picked = pickedIds || [];
        regroup();
      },
      focus: function (ids) {
        var chosen = ids ? pins.filter(function (p) { return ids.indexOf(p.id) >= 0; }) : [];
        if (!ready) { pending = ids; return; }
        if (!chosen.length) { move(home(), 9, 1200); return; }
        var bounds = new maplibregl.LngLatBounds();
        chosen.forEach(function (p) { bounds.extend([p.lon, p.lat]); });
        move(bounds, 10, 1400);
      }
    };
    return api;
  }

  /* ---------- fallback: the hand-drawn outline ---------- */
  var OUTLINE = 'M10 12 L140 12 L145 29 L280 37 L290 26 L317 29 L320 52 L325 75 L340 116 L362 160 L360 180 L371 206 L375 218 L380 232 L388 261 L384 315 L370 348 L345 352 L335 351 L300 296 L290 273 L275 249 L262 226 L252 209 L248 186 L255 133 L238 122 L210 87 L180 67 L140 93 L120 90 L105 64 L65 48 L25 52 L10 52Z';
  function svg(tag, attrs) {
    var node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    Object.keys(attrs).forEach(function (key) { node.setAttribute(key, attrs[key]); });
    return node;
  }
  function svgMap(frame, onPick) {
    var box = frame.querySelector('.map');
    box.classList.add('flat');
    var drawing = svg('svg', { class: 'map-svg', viewBox: '0 0 400 365', role: 'img',
      'aria-label': 'Outline of Florida with a dot for each place that has a painting for sale' });
    drawing.appendChild(svg('path', { d: OUTLINE }));
    var spots = svg('g', {});
    drawing.appendChild(spots);
    box.appendChild(drawing);
    function at(p) { return [(p.lon + 87.8) * 50, (31.2 - p.lat) * 58]; }
    return {
      draw: function (list, picked) {
        picked = picked || [];
        var groups = [];
        list.forEach(function (p) {
          var xy = at(p);
          for (var i = 0; i < groups.length; i++) {
            if (Math.hypot(groups[i].x - xy[0], groups[i].y - xy[1]) < 20) { groups[i].pins.push(p); return; }
          }
          groups.push({ x: xy[0], y: xy[1], pins: [p] });
        });
        spots.textContent = '';
        groups.forEach(function (g) {
          var r = 11 + Math.min(g.pins.length, 6) * 1.5;
          var ids = g.pins.map(function (p) { return p.id; });
          var on = ids.some(function (id) { return picked.indexOf(id) >= 0; });
          var node = svg('g', { class: 'spot' + (on ? ' on' : ''), 'aria-hidden': 'true' });
          var reach = 22 * 400 / (drawing.getBoundingClientRect().width || 318);
          node.appendChild(svg('circle', { cx: g.x, cy: g.y, r: Math.max(r, reach), class: 'hit' }));
          if (g.pins.some(function (p) { return p.fresh; })) node.appendChild(svg('circle', { cx: g.x, cy: g.y, r: r, class: 'halo' }));
          node.appendChild(svg('circle', { cx: g.x, cy: g.y, r: r, class: 'core' }));
          var label = svg('text', { x: g.x, y: g.y + 5.5, 'text-anchor': 'middle' });
          label.textContent = String(g.pins.length);
          node.appendChild(label);
          var name = svg('title', {});
          name.textContent = describe(g.pins);
          node.appendChild(name);
          node.addEventListener('click', function () { onPick(ids, townsOf(g.pins)); });
          spots.appendChild(node);
        });
      },
      focus: function () {}
    };
  }

  window.HWMap = function (frame, onPick) {
    var last = { pins: [], picked: [] }, impl = null;
    function flat() { impl = svgMap(frame, onPick); impl.draw(last.pins, last.picked); }
    if (canDrawGL()) {
      try { impl = glMap(frame, onPick, flat); } catch (e) { impl = null; }
    }
    if (!impl) impl = svgMap(frame, onPick);
    return {
      draw: function (pins, picked) { last = { pins: pins, picked: picked }; impl.draw(pins, picked); },
      focus: function (ids) { impl.focus(ids); }
    };
  };
})();
