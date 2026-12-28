// Gather – UI: router, list/map views, date filter, event page, private posting form.
(function () {
  const D = window.GatherDates;
  const Data = window.GatherData;
  const Areas = window.GatherAreas;
  const Auth = window.GatherAuth;
  const JERUSALEM = [31.778, 35.218];
  const TILE_URL = "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png";
  const TILE_ATTR = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>';

  // Screen-reader note for links with target="_blank".
  const NEW_TAB = '<span class="sr-only"> (נפתח בחלון חדש)</span>';

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  const store = {
    get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* ignore */ } },
  };

  const state = {
    events: [],
    venues: [],
    filter: null,
    freeOnly: false,
    query: "",
    area: "",
    filterBeforeSearch: null,
    audience: "",
    view: store.get("gather_view") || "list",
    map: null,
    markers: null,
    selectedKey: null,
    pickMap: null,
    pickMarker: null,
    picked: null,
  };

  // Inline SVG icons (stroke-based, inherit currentColor).
  const ICONS = {
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    pin: '<path d="M12 21s-7-6.2-7-11.5A7 7 0 0 1 19 9.5C19 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/>',
    calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    ticket: '<path d="M3 9a2 2 0 0 0 0 6v3h18v-3a2 2 0 0 1 0-6V6H3zM13 6v2M13 11v2M13 16v2"/>',
    map: '<path d="M9 4 3 6v14l6-2 6 2 6-2V4l-6 2-6-2zM9 4v14M15 6v14"/>',
    nav: '<path d="m3 11 18-8-8 18-2-8-8-2z"/>',
    compass: '<circle cx="12" cy="12" r="9"/><path d="m15.5 8.5-2 5-5 2 2-5 5-2z"/>',
    doc: '<path d="M14 3H6v18h12V7l-4-4zM14 3v4h4M9 13h6M9 17h6"/>',
    external: '<path d="M14 4h6v6M20 4 10 14M18 14v6H4V6h6"/>',
    back: '<path d="M5 12h14M13 6l6 6-6 6"/>',
    chevron: '<path d="m15 6-6 6 6 6"/>',
    close: '<path d="M6 6l12 12M18 6 6 18"/>',
    share: '<circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="m8.6 13.5 6.8 4M15.4 6.5l-6.8 4"/>',
    calAdd: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4M12 13v5M9.5 15.5h5"/>',
    check: '<path d="m5 12 5 5 9-10"/>',
    shield: '<path d="M12 3 4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6l-8-3z"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
    wallet: '<path d="M3 7h16a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7zM3 7l12-4v4M16 13h.01"/>',
  };
  const icon = (name, cls) =>
    `<svg class="icon${cls ? " " + cls : ""}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name]}</svg>`;

  // ---------- helpers ----------
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }

  function safeUrl(u) {
    try {
      const x = new URL(u);
      return x.protocol === "https:" || x.protocol === "http:" ? x.href : "";
    } catch (e) { return ""; }
  }

  function upcoming(now) {
    return state.events.filter((e) => D.endOf(e) > now);
  }

  // Case, Hebrew vowel marks and quote characters do not matter when searching, and neither does
  // a single or double yod / vav ("שניה" finds "שנייה" and the other way round).
  function searchText(s) {
    return String(s || "").toLowerCase().replace(/[\u0591-\u05BD\u05BF-\u05C7"'`\u05F3\u05F4\u2018\u2019\u201C\u201D]/g, "")
      .replace(/י{2,}/g, "י").replace(/ו{2,}/g, "ו");
  }

  // Every word of the query must appear somewhere in the event.
  function matchesQuery(ev) {
    const words = searchText(state.query).split(/\s+/).filter(Boolean);
    if (!words.length) return true;
    const text = searchText([ev.title, ev.description, ev.venue_name, ev.address].join(" "));
    return words.every((w) => text.includes(w));
  }

  function inFilter(filter, now) {
    return upcoming(now).filter((e) => D.inRange(e, filter, now) && (!state.freeOnly || e.is_free) && matchesQuery(e) &&
      (!state.area || Areas.of(e) === state.area) &&
      (!state.audience || (e.audiences || []).includes(state.audience)));
  }

  function visible() {
    return inFilter(state.filter, new Date());
  }

  function timeText(ev) {
    let t = D.timeLabel(ev.start_time);
    if (ev.end_time) t += "–" + D.timeLabel(ev.end_time);
    return t;
  }

  // is_free is null when the source does not state a price: do not claim it is paid.
  function priceText(ev) {
    if (ev.is_free) return "כניסה חופשית";
    return ev.price_text || (ev.is_free === false ? "בתשלום" : "מחיר לא צוין");
  }

  function priceBadge(ev) {
    const cls = ev.is_free ? " badge-free" : ev.is_free === false || ev.price_text ? " badge-paid" : "";
    return `<span class="badge${cls}">${esc(priceText(ev))}</span>`;
  }

  function tagBadges(ev) {
    return `${priceBadge(ev)}
      ${ev.origin === "private" ? '<span class="badge badge-private">אירוע פרטי</span>' : ""}
      ${ev.sample ? '<span class="badge badge-sample">דוגמה</span>' : ""}`;
  }

  function placeText(ev) {
    return ev.venue_name || ev.address || "";
  }

  // Only neighborhoods that have an upcoming event are offered.
  function renderAreaOptions() {
    const present = new Set(upcoming(new Date()).map(Areas.of));
    $("#area-filter").insertAdjacentHTML("beforeend",
      Areas.names.filter((n) => present.has(n)).map((n) => `<option value="${esc(n)}">${esc(n)}</option>`).join(""));
  }

  // ---------- default filter ----------
  function defaultFilter() {
    const now = new Date();
    const todayCount = upcoming(now).filter((e) => D.inRange(e, "today", now)).length;
    if (todayCount > 10) return "today";
    // A quiet weekend must not leave the first screen empty.
    return upcoming(now).some((e) => D.inRange(e, "weekend", now)) ? "weekend" : "upcoming";
  }

  // Decorative arch (tiles, sun or waves, see style.css). The same event always gets the same one.
  const ARCHES = ["tile", "sun", "waves", "pom"];
  function arch(ev, extra) {
    const key = String(ev.id) + ev.title;
    let n = 0;
    for (let i = 0; i < key.length; i++) n = Math.imul(n ^ key.charCodeAt(i), 16777619) >>> 0;
    return `<span class="arch arch-${ARCHES[(n >>> 16) % ARCHES.length]}${extra ? " " + extra : ""}" aria-hidden="true"></span>`;
  }

  // ---------- main screen ----------
  function renderChips() {
    const now = new Date();
    $$(".chip").forEach((b) => {
      const on = b.dataset.filter === state.filter;
      b.classList.toggle("active", on);
      b.setAttribute("aria-pressed", on);
      const label = b.dataset.label || (b.dataset.label = b.textContent.trim());
      b.innerHTML = on
        ? `${esc(label)} <span class="pill-count">${inFilter(b.dataset.filter, now).length}</span>`
        : esc(label);
    });
    $$(".toggle-btn").forEach((b) => {
      const on = b.dataset.view === state.view;
      b.classList.toggle("active", on);
      b.setAttribute("aria-pressed", on);
    });
    $("#free-only").setAttribute("aria-pressed", state.freeOnly);
    $$(".aud").forEach((b) => {
      const on = b.dataset.audience === state.audience;
      b.classList.toggle("active", on);
      b.setAttribute("aria-pressed", on);
    });
  }

  // The nearest event is featured: a large arch, with its day next to the time.
  function cardHtml(ev, featured) {
    return `
      <a class="card${featured ? " card-featured" : ""}" href="#/event/${encodeURIComponent(ev.id)}">
        ${arch(ev)}
        <div class="card-body">
          <div class="card-time">${icon("clock", "icon-sm")}<span>${featured ? esc(D.dayLabel(ev.start_time)) + "<br>" : ""}${esc(timeText(ev))}</span></div>
          <h3 class="card-title">${esc(ev.title)}</h3>
          ${placeText(ev) ? `<div class="card-place">${icon("pin", "icon-sm")}<span>${esc(placeText(ev))}</span></div>` : ""}
          <div class="card-tags">${tagBadges(ev)}</div>
        </div>
      </a>`;
  }

  function renderList(list) {
    const el = $("#list");
    if (!list.length) { el.innerHTML = ""; return; }
    // The featured card sits above the day groups; its heading is for screen readers only.
    let html = `<h2 class="sr-only">האירוע הקרוב</h2>${cardHtml(list[0], true)}`;
    let lastDay = null;
    for (const ev of list.slice(1)) {
      const day = D.dayKey(ev.start_time);
      if (day !== lastDay) {
        html += `<h2 class="day">${esc(D.dayLabel(ev.start_time))}</h2>`;
        lastDay = day;
      }
      html += cardHtml(ev, false);
    }
    el.innerHTML = html;
  }

  function addZoom(map) {
    L.control.zoom({ zoomInTitle: "הגדלת המפה", zoomOutTitle: "הקטנת המפה" }).addTo(map);
  }

  // Events at the same coordinates share one pin.
  function placeKey(ev) {
    return `${ev.lat.toFixed(5)},${ev.lng.toFixed(5)}`;
  }

  function pinName(events) {
    const ev = events[0];
    if (events.length === 1) return `${ev.title}, ${D.dayLabel(ev.start_time)}, ${placeText(ev)}`;
    return `${ev.venue_name || placeText(ev)}, ${events.length} אירועים`;
  }

  // Screen-reader name for a map pin. Leaflet's `alt` only applies to <img> icons, and
  // setIcon() replaces the element, so this is set again whenever the icon changes.
  function labelMarker(m) {
    const el = m.getElement();
    if (el) el.setAttribute("aria-label", pinName(m.events));
  }

  function markerFor(key) {
    let found = null;
    if (state.markers) state.markers.eachLayer((m) => { if (m.key === key) found = m; });
    return found;
  }

  // Close the map card and, if focus was inside it, return focus to its pin.
  function closeMapCard() {
    const card = $("#map-card");
    const pin = markerFor(state.selectedKey);
    const hadFocus = card.contains(document.activeElement);
    selectOnMap(null);
    const el = pin && pin.getElement();
    if (hadFocus && el) el.focus({ preventScroll: true });
  }

  function ensureMap() {
    if (state.map) return;
    state.map = L.map("map", { zoomControl: false }).setView(JERUSALEM, 14);
    addZoom(state.map);
    L.tileLayer(TILE_URL, { maxZoom: 19, attribution: TILE_ATTR }).addTo(state.map);
    state.markers = L.layerGroup().addTo(state.map);
    state.map.on("click", () => selectOnMap(null));
    // Keyboard: Enter or Space on a focused pin opens its card. Handled here because Leaflet's own
    // Enter→click also reaches the map's click handler above, which closes the card again.
    state.map.getContainer().addEventListener("keydown", (k) => {
      if (k.key !== "Enter" && k.key !== " ") return;
      let hit = null;
      state.markers.eachLayer((m) => { if (m.getElement() === k.target) hit = m; });
      if (!hit) return;
      k.preventDefault();
      k.stopPropagation();
      selectOnMap(hit, true);
    });
  }

  function pinIcon(events, selected) {
    const many = events.length > 1;
    const cls = "pin" + (events.every((e) => e.is_free) ? " free" : "") +
      (selected ? " selected" : "") + (many ? " many" : "");
    return L.divIcon({
      className: "",
      html: `<div class="${cls}"><span>${many ? events.length : ""}</span></div>`,
      iconSize: [36, 36],
      iconAnchor: [18, 36],
    });
  }

  const CLOSE_CARD = () =>
    `<button class="map-card-close" type="button" aria-label="סגירת פרטי האירוע">${icon("close")}</button>`;

  function eventCardHtml(ev) {
    return `
      ${CLOSE_CARD()}
      <div class="card-tags">${tagBadges(ev)}</div>
      <div class="card-time" style="margin-top:10px">${icon("clock", "icon-sm")}<span>${esc(D.dayLabel(ev.start_time))} · ${esc(timeText(ev))}</span></div>
      <h3 class="card-title">${esc(ev.title)}</h3>
      ${placeText(ev) ? `<div class="card-place">${icon("pin", "icon-sm")}<span>${esc(placeText(ev))}</span></div>` : ""}
      <div class="map-card-actions">
        <a class="btn btn-primary" href="#/event/${encodeURIComponent(ev.id)}">לפרטים ${icon("chevron")}</a>
      </div>`;
  }

  function placeCardHtml(events) {
    const ev = events[0];
    return `
      ${CLOSE_CARD()}
      <h3 class="card-title">${esc(ev.venue_name || placeText(ev))} · ${events.length} אירועים</h3>
      <ul class="map-card-list">${events.map((e) => `
        <li><a href="#/event/${encodeURIComponent(e.id)}">
          <span class="card-time">${esc(D.dayLabel(e.start_time))} · ${esc(timeText(e))}</span>
          <span>${esc(e.title)}</span>
        </a></li>`).join("")}
      </ul>`;
  }

  // marker: the picked pin, or null to close the card.
  // focusCard: move keyboard focus into the card (when the user picked a pin).
  function selectOnMap(marker, focusCard) {
    state.selectedKey = marker ? marker.key : null;
    const card = $("#map-card");
    state.markers.eachLayer((m) => {
      m.setIcon(pinIcon(m.events, m.key === state.selectedKey));
      labelMarker(m);
    });
    if (!marker) { card.hidden = true; card.innerHTML = ""; return; }
    const { events } = marker;
    card.innerHTML = events.length === 1 ? eventCardHtml(events[0]) : placeCardHtml(events);
    card.querySelector(".map-card-close").addEventListener("click", closeMapCard);
    card.onkeydown = (k) => { if (k.key === "Escape") closeMapCard(); };
    card.hidden = false;
    if (focusCard) card.querySelector("a").focus({ preventScroll: true });
  }

  function renderMap(list) {
    ensureMap();
    state.markers.clearLayers();
    const places = new Map();
    for (const ev of list) {
      if (typeof ev.lat !== "number" || typeof ev.lng !== "number") continue;
      const key = placeKey(ev);
      if (!places.has(key)) places.set(key, []);
      places.get(key).push(ev);
    }
    const pts = [];
    for (const [key, events] of places) {
      const { lat, lng } = events[0];
      const m = L.marker([lat, lng], {
        icon: pinIcon(events, key === state.selectedKey),
        title: pinName(events),
        keyboard: true,
      });
      m.key = key;
      m.events = events;
      m.on("click", (e) => { L.DomEvent.stopPropagation(e); selectOnMap(m, true); });
      m.addTo(state.markers);
      labelMarker(m);
      pts.push([lat, lng]);
    }
    selectOnMap(markerFor(state.selectedKey));
    // Leaflet needs a size recalculation after the container is unhidden.
    setTimeout(() => {
      state.map.invalidateSize();
      if (pts.length > 1) state.map.fitBounds(pts, { padding: [40, 40], maxZoom: 15 });
      else if (pts.length === 1) state.map.setView(pts[0], 15);
    }, 0);
  }

  // The filters live in the address, so a link opens the same view: ?area=...&when=upcoming
  const RANGES = ["today", "week", "weekend", "upcoming"];

  function writeUrl() {
    const url = new URL(location.href);
    const values = {
      q: state.query.trim(), area: state.area, aud: state.audience, free: state.freeOnly ? "1" : "",
      when: hasFilters() ? state.filter : "",
    };
    for (const [key, value] of Object.entries(values)) {
      if (value) url.searchParams.set(key, value);
      else url.searchParams.delete(key);
    }
    history.replaceState(history.state, "", url);
  }

  // Unknown values from a hand-edited or outdated link are ignored.
  function readUrl() {
    const p = new URLSearchParams(location.search);
    const has = (selector, attr, value) => $$(selector).some((el) => el[attr] === value);
    state.query = $("#search").value = (p.get("q") || "").slice(0, 100);
    if (has("#area-filter option", "value", p.get("area"))) state.area = $("#area-filter").value = p.get("area");
    if ($$(".aud").some((b) => b.dataset.audience === p.get("aud"))) state.audience = p.get("aud");
    state.freeOnly = p.get("free") === "1";
    if (RANGES.includes(p.get("when"))) state.filter = p.get("when");
  }

  // The neighborhood chosen last time. A link that carries its own filters wins over it.
  function restoreArea() {
    const params = new URLSearchParams(location.search);
    if (["q", "area", "aud", "free", "when"].some((key) => params.has(key))) return;
    const saved = store.get("gather_area");
    if (!$$("#area-filter option").some((o) => o.value && o.value === saved)) return;
    state.area = $("#area-filter").value = saved;
    state.filter = "upcoming";
  }

  async function sharePage() {
    const label = $("#share-label");
    try {
      if (navigator.share) return await navigator.share({ title: document.title, url: location.href });
      await navigator.clipboard.writeText(location.href);
      label.textContent = "הקישור הועתק";
    } catch (ex) {
      if (ex.name === "AbortError") return; // the visitor closed the share sheet
      label.textContent = "לא הועתק";
    }
    setTimeout(() => { label.textContent = "שיתוף"; }, 3000);
  }

  function hasFilters() {
    return !!(state.query.trim() || state.area || state.audience || state.freeOnly);
  }

  // Back to what a first visit shows: no search, neighborhood, audience or price filter.
  function clearFilters() {
    state.query = $("#search").value = "";
    state.area = $("#area-filter").value = "";
    store.set("gather_area", "");
    state.audience = "";
    state.freeOnly = false;
    state.filterBeforeSearch = null;
    state.filter = defaultFilter();
    renderMain();
    $("#search").focus({ preventScroll: true }); // the button that had focus is now hidden
  }

  // Widen the dates first and keep what the visitor chose; drop the rest only if still empty.
  function showAll() {
    state.filter = "upcoming";
    state.filterBeforeSearch = null;
    if (!visible().length) {
      state.query = $("#search").value = "";
      state.area = $("#area-filter").value = "";
      state.audience = "";
      state.freeOnly = false;
    }
    renderMain();
    $("#search").focus({ preventScroll: true }); // the button that had focus is now hidden
  }

  function renderMain() {
    $("#clear-filters").hidden = !hasFilters();
    writeUrl();
    renderChips();
    const list = visible();
    const notice = $("#notice");
    if (!list.length) {
      const any = upcoming(new Date()).length;
      notice.textContent = state.query.trim()
        ? "לא נמצאו אירועים שמתאימים לחיפוש בטווח הזה."
        : any
        ? (state.audience ? "אין אירועים לקהל הזה בטווח הזה. נסו טווח או קהל אחר."
          : "אין אירועים בטווח הזה. נסו טווח אחר.")
        : "עדיין אין אירועים קרובים. בדקו שוב בקרוב!";
      notice.hidden = false;
    } else {
      notice.hidden = true;
    }
    // Offered only on an empty screen that the button can fill.
    $("#show-all").hidden = !!list.length || !upcoming(new Date()).length;
    $("#results-status").textContent = !list.length ? notice.textContent
      : list.length === 1 ? "מוצג אירוע אחד" : `מוצגים ${list.length} אירועים`;
    const isMap = state.view === "map";
    $("#screen-main").classList.toggle("is-map", isMap);
    $("#list").hidden = isMap;
    $("#map-wrap").hidden = !isMap;
    if (isMap) renderMap(list); else renderList(list);
  }

  // ---------- event page ----------
  function renderEvent(id) {
    const el = $("#screen-event");
    const ev = state.events.find((e) => String(e.id) === id);
    if (!ev) {
      el.innerHTML = `<a href="#/" class="back">${icon("back", "icon-sm")} חזרה לאירועים</a>
        <h1 class="page-title" tabindex="-1">האירוע לא נמצא</h1>
        <p class="lead">ייתכן שהאירוע כבר עבר או הוסר.</p>`;
      document.title = "האירוע לא נמצא – Gather";
      return;
    }
    const src = safeUrl(ev.source_url);
    const pay = safeUrl(ev.payment_link);
    const hasPt = typeof ev.lat === "number" && typeof ev.lng === "number";
    const q = hasPt ? `${ev.lat},${ev.lng}` : encodeURIComponent((ev.address || ev.venue_name || "") + " ירושלים");
    const gmaps = `https://www.google.com/maps/search/?api=1&query=${q}`;
    const waze = hasPt
      ? `https://waze.com/ul?ll=${ev.lat},${ev.lng}&navigate=yes`
      : `https://waze.com/ul?q=${q}&navigate=yes`;
    const past = D.endOf(ev) <= new Date();
    const isPrivate = ev.origin === "private";

    el.innerHTML = `
      <a href="#/" class="back">${icon("back", "icon-sm")} חזרה לאירועים</a>
      ${arch(ev, "arch-hero")}
      <div class="event-tags">
        ${tagBadges(ev)}
        ${past ? '<span class="badge badge-past">האירוע הסתיים</span>' : ""}
      </div>
      <h1 class="page-title" tabindex="-1">${esc(ev.title)}</h1>
      ${isPrivate && ev.description ? `<p class="desc">${esc(ev.description)}</p>` : ""}

      <div class="panel panel-low">
        <dl class="facts">
          <div class="fact">
            <span class="fact-icon">${icon("calendar")}</span>
            <div><dt>מתי</dt>
              <dd><div class="fact-main">${esc(D.dayLabel(ev.start_time))}</div>
                <div class="fact-sub">${esc(timeText(ev))}</div></dd></div>
          </div>
          <div class="fact">
            <span class="fact-icon">${icon("pin")}</span>
            <div><dt>איפה</dt>
              <dd><div class="fact-main">${esc(ev.venue_name || ev.address || "")}</div>
                ${ev.venue_name && ev.address ? `<div class="fact-sub">${esc(ev.address)}</div>` : ""}</dd></div>
          </div>
          <div class="fact">
            <span class="fact-icon${ev.is_free ? " ok" : ""}">${icon("ticket")}</span>
            <div><dt>כניסה</dt>
              <dd><div class="fact-main">${esc(priceText(ev))}</div>
                ${ev.is_free ? '<div class="fact-sub">בלי כרטיס מראש</div>' : ""}</dd></div>
          </div>
        </dl>
      </div>

      <div class="panel">
        <div class="panel-head"><span>${icon("map")} מיקום</span></div>
        ${hasPt ? '<div id="event-map" class="event-map" role="region" aria-label="מפת מיקום האירוע"></div>' : ""}
        <div class="btn-row">
          <a class="btn btn-secondary" href="${esc(gmaps)}" target="_blank" rel="noopener">${icon("compass", "icon-sm")} Google Maps${NEW_TAB}</a>
          <a class="btn btn-secondary" href="${esc(waze)}" target="_blank" rel="noopener">${icon("nav", "icon-sm")} Waze${NEW_TAB}</a>
        </div>
      </div>

      <div class="panel panel-low">
        <div class="panel-head"><span>${icon("shield")} מקור המידע</span></div>
        <div class="source-row">
          ${icon("doc")}
          <div>
            <div class="source-title">${isPrivate ? "אירוע שפורסם על ידי משתמש" : "נאסף ממקור ציבורי" + (ev.source_name ? " · " + esc(ev.source_name) : "")}</div>
            <div class="fact-sub">${isPrivate ? "עבר אישור של צוות Gather לפני הפרסום." : "כדאי לוודא את הפרטים במקור לפני שיוצאים."}</div>
          </div>
        </div>
        ${!isPrivate && src ? `<a class="link-row" href="${esc(src)}" target="_blank" rel="noopener"><span>לעמוד המקורי${NEW_TAB}</span>${icon("external", "icon-sm")}</a>` : ""}
      </div>

      <div class="actions">
        ${pay ? `<a class="btn btn-primary btn-lg" href="${esc(pay)}" target="_blank" rel="noopener">${icon("wallet")} לתשלום${NEW_TAB}</a>` : ""}
        ${past ? "" : `<button type="button" class="btn ${pay ? "btn-secondary" : "btn-primary btn-lg"}" id="add-cal">${icon("calAdd")} הוספה ליומן</button>`}
        <button type="button" class="btn btn-secondary" id="share-ev">${icon("share")} שיתוף האירוע</button>
      </div>
    `;
    if (hasPt) {
      const m = L.map("event-map", { zoomControl: false, dragging: false, scrollWheelZoom: false, keyboard: false, attributionControl: true })
        .setView([ev.lat, ev.lng], 16);
      L.tileLayer(TILE_URL, { maxZoom: 19, attribution: TILE_ATTR }).addTo(m);
      L.marker([ev.lat, ev.lng], { icon: pinIcon([ev], false), interactive: false, keyboard: false }).addTo(m);
    }
    const cal = $("#add-cal");
    if (cal) cal.addEventListener("click", () => downloadIcs(ev));
    $("#share-ev").addEventListener("click", (e) => shareEvent(ev, e.currentTarget));
    document.title = ev.title + " – Gather";
  }

  // ---------- calendar & share ----------
  function icsDate(d) {
    return new Date(d).toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
  }
  function icsText(s) {
    return String(s || "").replace(/\\/g, "\\\\").replace(/;/g, "\\;").replace(/,/g, "\\,").replace(/\r?\n/g, "\\n");
  }

  function downloadIcs(ev) {
    const lines = [
      "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Gather//Jerusalem//HE", "BEGIN:VEVENT",
      `UID:${icsText(ev.id)}@gather`,
      `DTSTAMP:${icsDate(new Date())}`,
      `DTSTART:${icsDate(ev.start_time)}`,
      `DTEND:${icsDate(D.endOf(ev))}`,
      `SUMMARY:${icsText(ev.title)}`,
      `LOCATION:${icsText([ev.venue_name, ev.address].filter(Boolean).join(", "))}`,
      ev.origin === "private" && ev.description ? `DESCRIPTION:${icsText(ev.description)}` : "",
      "END:VEVENT", "END:VCALENDAR",
    ].filter(Boolean);
    const blob = new Blob([lines.join("\r\n")], { type: "text/calendar;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "gather-event.ics";
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 0);
  }

  async function shareEvent(ev, btn) {
    const url = location.href;
    try {
      if (navigator.share) { await navigator.share({ title: ev.title, url }); return; }
      await navigator.clipboard.writeText(url);
      const old = btn.innerHTML;
      btn.innerHTML = `${icon("check")} הקישור הועתק`;
      setTimeout(() => { btn.innerHTML = old; }, 2000);
    } catch (e) { /* user cancelled or clipboard blocked */ }
  }

  // ---------- posting form ----------
  function initPostForm() {
    const form = $("#post-form");
    const dl = $("#venue-list");
    dl.innerHTML = state.venues.map((v) => `<option value="${esc(v.name)}">`).join("");

    // Choosing a known venue fills the pin.
    const syncVenueChips = () => {
      const val = form.address.value.trim();
      $$(".quick-chip").forEach((c) => c.classList.toggle("active", c.dataset.name === val));
    };
    form.address.addEventListener("change", () => {
      const v = state.venues.find((x) => x.name === form.address.value.trim());
      if (v) setPick(v.lat, v.lng, true);
      syncVenueChips();
    });
    form.address.addEventListener("input", syncVenueChips);

    // Quick picks: a few known venues as one-tap chips.
    const chips = $("#venue-chips");
    chips.innerHTML = state.venues.slice(0, 6)
      .map((v) => `<button type="button" class="quick-chip" data-name="${esc(v.name)}">${esc(v.name)}</button>`)
      .join("");
    chips.addEventListener("click", (e) => {
      const b = e.target.closest(".quick-chip");
      if (!b) return;
      const v = state.venues.find((x) => x.name === b.dataset.name);
      if (!v) return;
      form.address.value = v.name;
      setPick(v.lat, v.lng, true);
      syncVenueChips();
    });

    // Live character counters.
    $$(".counter").forEach((c) => {
      const input = document.getElementById(c.dataset.for);
      const update = () => { c.textContent = `${input.value.length}/${input.maxLength}`; };
      input.addEventListener("input", update);
      input.form.addEventListener("reset", () => setTimeout(update, 0));
      update();
    });

    form.querySelectorAll('input[name="price"]').forEach((r) =>
      r.addEventListener("change", () => {
        $("#paid-fields").hidden = form.price.value !== "paid";
      })
    );

    const today = new Date();
    form.date.min = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;

    // Keyboard alternative to clicking the map.
    $("#pick-center").addEventListener("click", () => {
      const c = state.pickMap.getCenter();
      setPick(c.lat, c.lng, false);
    });

    form.addEventListener("submit", onSubmit);
  }

  function ensurePickMap() {
    if (state.pickMap) { setTimeout(() => state.pickMap.invalidateSize(), 0); return; }
    state.pickMap = L.map("pick-map", { zoomControl: false }).setView(JERUSALEM, 14);
    addZoom(state.pickMap);
    L.tileLayer(TILE_URL, { maxZoom: 19, attribution: TILE_ATTR }).addTo(state.pickMap);
    state.pickMap.on("click", (e) => setPick(e.latlng.lat, e.latlng.lng, false));
    setTimeout(() => state.pickMap.invalidateSize(), 0);
  }

  function setPick(lat, lng, pan) {
    state.picked = { lat: +lat.toFixed(6), lng: +lng.toFixed(6) };
    $("#pick-status").textContent = `המיקום סומן על המפה (${state.picked.lat}, ${state.picked.lng}).`;
    if (!state.pickMap) return;
    if (state.pickMarker) state.pickMarker.setLatLng([lat, lng]);
    else state.pickMarker = L.marker([lat, lng], { alt: "המיקום שסומן", keyboard: false }).addTo(state.pickMap);
    if (pan) state.pickMap.setView([lat, lng], 16);
  }

  // Local date + time → ISO string with the browser's offset (+02:00 / +03:00 in Israel).
  function toIso(dateStr, timeStr) {
    const d = new Date(`${dateStr}T${timeStr}:00`);
    const off = -d.getTimezoneOffset();
    const sign = off >= 0 ? "+" : "-";
    const hh = String(Math.floor(Math.abs(off) / 60)).padStart(2, "0");
    const mm = String(Math.abs(off) % 60).padStart(2, "0");
    return `${dateStr}T${timeStr}:00${sign}${hh}:${mm}`;
  }

  // An end time earlier than the start time is on the next day: a jam from 22:00 to 01:00.
  function endIso(dateStr, startStr, endStr) {
    const day = new Date(`${dateStr}T12:00:00Z`);
    if (endStr < startStr) day.setUTCDate(day.getUTCDate() + 1);
    return toIso(day.toISOString().slice(0, 10), endStr);
  }

  async function onSubmit(e) {
    e.preventDefault();
    const form = e.target;
    const err = $("#form-error");
    const f = (n) => (form[n].value || "").trim();
    const problems = [];
    const invalid = [];
    const missing = (el, label) => { problems.push(label); invalid.push(el); };
    form.querySelectorAll("[aria-describedby='form-error']").forEach((el) => {
      el.removeAttribute("aria-invalid");
      el.removeAttribute("aria-describedby");
    });

    if (!f("title")) missing(form["title"], "שם האירוע");
    if (!f("date")) missing(form["date"], "תאריך");
    if (!f("start")) missing(form["start"], "שעת התחלה");
    if (!f("address")) missing(form["address"], "כתובת");
    if (!state.picked) missing($("#pick-center"), "סימון על המפה");
    if (!f("description")) missing(form["description"], "תיאור");
    if (!f("contact")) missing(form["contact"], "פרטי קשר");

    let msg = problems.length ? "חסרים: " + problems.join(", ") : "";
    if (!msg && f("date") && f("start")) {
      const start = new Date(toIso(f("date"), f("start")));
      if (start <= new Date()) {
        msg = "מועד האירוע חייב להיות בעתיד.";
        invalid.push(form.date, form.start);
      }
      if (!msg && f("end")) {
        // Past midnight is allowed, but not a range so long that it is probably a typo.
        const hours = (new Date(endIso(f("date"), f("start"), f("end"))) - start) / 3600000;
        if (hours === 0 || (f("end") < f("start") && hours > 12)) {
          msg = "בדקו את שעת הסיום. אירוע שנמשך אל אחרי חצות יכול להימשך עד 12 שעות.";
          invalid.push(form.end);
        }
      }
    }
    const paid = form.price.value === "paid";
    if (!msg && paid && f("payment_link") && !safeUrl(f("payment_link"))) {
      msg = "קישור התשלום אינו תקין. הזינו כתובת מלאה שמתחילה ב-https://";
      invalid.push(form.payment_link);
    }

    if (msg) {
      err.hidden = false;
      err.textContent = msg;
      invalid.forEach((el) => {
        if (el.tagName !== "BUTTON") el.setAttribute("aria-invalid", "true");
        el.setAttribute("aria-describedby", "form-error");
      });
      invalid[0].focus();
      return;
    }
    err.hidden = true;

    const btn = form.querySelector('button[type="submit"]');
    btn.disabled = true;
    try {
      const sent = await Data.submitPrivate({
        title: f("title"),
        description: f("description"),
        start_time: toIso(f("date"), f("start")),
        end_time: f("end") ? endIso(f("date"), f("start"), f("end")) : null,
        venue_name: null,
        address: f("address"),
        lat: state.picked.lat,
        lng: state.picked.lng,
        is_free: !paid,
        price_text: paid ? f("price_text") || null : null,
        payment_link: paid && f("payment_link") ? safeUrl(f("payment_link")) : null,
        poster_contact: f("contact"),
        audiences: Array.from(form.querySelectorAll('input[name="audiences"]:checked'), (c) => c.value),
      });
      form.hidden = true;
      const done = $("#post-done");
      done.innerHTML = `<div class="done-icon">${icon("check")}</div>
        <h2 tabindex="-1">תודה! האירוע נשלח</h2>
        <p class="lead">הצוות יעבור עליו, והוא יפורסם לאחר אישור.</p>
        ${sent.demo ? '<p class="muted">(מצב הדגמה: האירוע לא נשמר.)</p>' : ""}
        <a class="btn btn-primary" href="#/">חזרה לאירועים</a>`;
      done.hidden = false;
      done.querySelector("h2").focus();
    } catch (ex) {
      if (ex.code === "SIGNED_OUT") { showPostAccess(); return; }
      err.textContent = "השליחה נכשלה. נסו שוב בעוד רגע.";
      err.hidden = false;
      console.error(ex);
    } finally {
      btn.disabled = false;
    }
  }

  function resetPostForm() {
    const form = $("#post-form");
    if (!$("#post-done").hidden) {
      form.reset();
      $("#paid-fields").hidden = true;
      state.picked = null;
      $("#pick-status").textContent = "";
      if (state.pickMarker) { state.pickMarker.remove(); state.pickMarker = null; }
    }
    $("#post-done").hidden = true;
  }

  // The form for signed-in users (and in demo mode), the sign-in panel for everyone else.
  function showPostAccess() {
    const allowed = !Auth.enabled || Boolean(Auth.user());
    $("#auth-panel").hidden = allowed;
    $("#post-form").hidden = !allowed || !$("#post-done").hidden;
    if (allowed) ensurePickMap();
  }

  // ---------- sign in ----------
  const AUTH_ERRORS = {
    INVALID_EMAIL_OR_PASSWORD: "אימייל או סיסמה שגויים.",
    INVALID_EMAIL: "כתובת האימייל אינה תקינה.",
    PASSWORD_TOO_SHORT: "הסיסמה קצרה מדי (לפחות 8 תווים).",
    PASSWORD_TOO_LONG: "הסיסמה ארוכה מדי.",
    USER_ALREADY_EXISTS: "כבר קיים חשבון עם האימייל הזה. נסו להתחבר.",
    USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL: "כבר קיים חשבון עם האימייל הזה. נסו להתחבר.",
    NO_SESSION: "הדפדפן לא שמר את ההתחברות. ייתכן שהוא חוסם עוגיות של צד שלישי.",
  };

  function authError(ex) {
    const err = $("#auth-error");
    err.textContent = (ex && AUTH_ERRORS[ex.code]) || "ההתחברות נכשלה. נסו שוב בעוד רגע.";
    err.hidden = false;
    if (ex) console.error(ex);
  }

  function initAuth() {
    const form = $("#auth-form");
    const submit = form.querySelector('button[type="submit"]');
    let signingUp = false;

    $("#auth-mode").addEventListener("click", () => {
      signingUp = !signingUp;
      $("#auth-name").hidden = !signingUp;
      form.password.autocomplete = signingUp ? "new-password" : "current-password";
      submit.textContent = signingUp ? "הרשמה" : "התחברות";
      $("#auth-mode").textContent = signingUp ? "יש לכם חשבון? התחברות" : "אין לכם חשבון? הרשמה";
      $("#auth-error").hidden = true;
    });

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const name = form.elements.namedItem("name").value.trim();
      const email = form.email.value.trim();
      const password = form.password.value;
      const err = $("#auth-error");
      if (!email || !password || (signingUp && !name)) {
        err.textContent = "מלאו את כל השדות.";
        err.hidden = false;
        return;
      }
      err.hidden = true;
      submit.disabled = true;
      try {
        if (signingUp) await Auth.signUp(name, email, password);
        else await Auth.signIn(email, password);
        form.reset();
      } catch (ex) {
        authError(ex);
      } finally {
        submit.disabled = false;
      }
    });

    $("#google-btn").addEventListener("click", async () => {
      try {
        store.set("gather_after_login", "1");
        await Auth.signInWithGoogle();
      } catch (ex) {
        authError(ex);
      }
    });

    $("#sign-out").addEventListener("click", () => Auth.signOut().catch(console.error));

    Auth.onChange((user) => {
      $("#sign-out").hidden = !user;
      $("#sign-out").title = user ? user.email : "";
      if (!$("#screen-post").hidden) showPostAccess();
    });
  }

  // ---------- contact form ----------
  async function onContactSubmit(e) {
    e.preventDefault();
    const form = e.target;
    const err = $("#contact-error");
    const f = (n) => (form[n].value || "").trim();
    form.querySelectorAll("[aria-describedby='contact-error']").forEach((el) => {
      el.removeAttribute("aria-invalid");
      el.removeAttribute("aria-describedby");
    });

    if (f("website")) return; // honeypot filled → bot, silently drop

    const problems = [];
    const invalid = [];
    const missing = (name, label) => { problems.push(label); invalid.push(form[name]); };
    if (!f("name")) missing("name", "שם");
    if (!f("contact")) missing("contact", "אימייל או טלפון");
    if (!f("message")) missing("message", "הודעה");
    let msg = problems.length ? "חסרים: " + problems.join(", ") : "";
    const c = f("contact");
    if (!msg && !/^\S+@\S+\.\S+$/.test(c) && !/^[+\d][\d\s-]{7,}$/.test(c)) {
      msg = "נא להזין אימייל או מספר טלפון תקינים.";
      invalid.push(form.contact);
    }
    if (msg) {
      err.hidden = false;
      err.textContent = msg;
      invalid.forEach((el) => {
        el.setAttribute("aria-invalid", "true");
        el.setAttribute("aria-describedby", "contact-error");
      });
      invalid[0].focus();
      return;
    }
    err.hidden = true;

    const btn = form.querySelector('button[type="submit"]');
    btn.disabled = true;
    try {
      const sent = await Data.submitContact({
        name: f("name"), contact: c, topic: form.topic.value, message: f("message"),
      });
      form.hidden = true;
      const done = $("#contact-done");
      done.innerHTML = `<div class="done-icon">${icon("check")}</div>
        <h2 tabindex="-1">תודה, ${esc(f("name"))}!</h2>
        <p class="lead">ההודעה התקבלה. נחזור אליכם בהקדם.</p>
        ${sent.demo ? '<p class="muted">(מצב הדגמה: ההודעה לא נשמרה.)</p>' : ""}
        <a class="btn btn-primary" href="#/">חזרה לאירועים</a>`;
      done.hidden = false;
      done.querySelector("h2").focus();
    } catch (ex) {
      err.textContent = "השליחה נכשלה. נסו שוב בעוד רגע.";
      err.hidden = false;
      console.error(ex);
    } finally {
      btn.disabled = false;
    }
  }

  function resetContactForm() {
    const form = $("#contact-form");
    if (!$("#contact-done").hidden) form.reset();
    form.hidden = false;
    $("#contact-done").hidden = true;
  }

  // ---------- router ----------
  const SECTIONS = {
    "screen-main": "גלו", "screen-event": "פרטי אירוע", "screen-post": "פרסום אירוע", "screen-accessibility": "נגישות",
    "screen-contact": "צרו קשר",
  };

  function show(id) {
    $$(".screen").forEach((s) => { s.hidden = s.id !== id; });
    $("#brand-section").textContent = SECTIONS[id] || "";
    $("#topbar-back").hidden = id !== "screen-event";
    $$("a.nav-item").forEach((a) => {
      const own = { post: "screen-post", contact: "screen-contact" }[a.dataset.nav];
      const on = own ? own === id : id !== "screen-post" && id !== "screen-contact";
      a.classList.toggle("active", on);
      if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    });
    window.scrollTo(0, 0);
  }

  function route() {
    const h = location.hash || "#/";
    document.title = "Gather – מה קורה בירושלים";
    if (h.startsWith("#/event/")) {
      show("screen-event");
      renderEvent(decodeURIComponent(h.slice(8)));
    } else if (h === "#/post") {
      document.title = "פרסום אירוע פרטי – Gather";
      resetPostForm();
      show("screen-post");
      showPostAccess();
    } else if (h === "#/contact") {
      document.title = "צרו קשר – Gather";
      resetContactForm();
      show("screen-contact");
    } else if (h === "#/accessibility") {
      document.title = "הצהרת נגישות – Gather";
      show("screen-accessibility");
    } else {
      show("screen-main");
      renderMain();
    }
  }

  // After in-page navigation, move focus to the new screen's heading (not on first load).
  function onNavigate() {
    route();
    const heading = $(".screen:not([hidden]) h1");
    if (heading) heading.focus({ preventScroll: true });
  }

  // ---------- contact details ----------
  // Come from contact-info.js. Without them the placeholder in index.html stays.
  function renderContactDetails() {
    const c = window.GATHER_A11Y_CONTACT || {};
    const email = c.email ? `<a href="mailto:${esc(c.email)}"><bdi>${esc(c.email)}</bdi></a>` : "";
    if (email) {
      const direct = $("#contact-direct");
      direct.innerHTML = `אפשר גם לשלוח לנו אימייל: ${email}`;
      direct.hidden = false;
    }
    const rows = [["שם", esc(c.name || "")], ["טלפון", esc(c.phone || "")], ["אימייל", email]].filter((r) => r[1]);
    if (!rows.length) return;
    $("#a11y-contact").innerHTML =
      `<ul>${rows.map(([label, value]) => `<li>${label}: <bdi>${value}</bdi></li>`).join("")}</ul>`;
  }

  // ---------- boot ----------
  async function boot() {
    $$(".chip").forEach((b) => b.addEventListener("click", () => {
      state.filter = b.dataset.filter;
      state.filterBeforeSearch = null;
      renderMain();
    }));
    $$(".toggle-btn").forEach((b) => b.addEventListener("click", () => {
      state.view = b.dataset.view;
      store.set("gather_view", state.view);
      renderMain();
    }));
    // A search covers all upcoming events; clearing it returns to the previous date range.
    $("#search").addEventListener("input", (e) => {
      const had = state.query.trim();
      state.query = e.target.value;
      const has = state.query.trim();
      if (!had && has) {
        state.filterBeforeSearch = state.filter;
        state.filter = "upcoming";
      } else if (had && !has && state.filterBeforeSearch) {
        state.filter = state.filterBeforeSearch;
        state.filterBeforeSearch = null;
      }
      renderMain();
    });
    // A neighborhood choice covers all upcoming events, so it does not open on an empty range.
    $("#area-filter").addEventListener("change", (e) => {
      state.area = e.target.value;
      store.set("gather_area", state.area);
      if (state.area) {
        state.filter = "upcoming";
        state.filterBeforeSearch = null;
      }
      renderMain();
    });
    $$(".aud").forEach((b) => b.addEventListener("click", () => {
      state.audience = b.dataset.audience;
      renderMain();
    }));
    $("#free-only").addEventListener("click", () => {
      state.freeOnly = !state.freeOnly;
      renderMain();
    });
    $("#clear-filters").addEventListener("click", clearFilters);
    $("#share-page").addEventListener("click", sharePage);
    $("#show-all").addEventListener("click", showAll);
    window.addEventListener("hashchange", onNavigate);
    renderContactDetails();

    $("#list").innerHTML = '<p class="muted loading">טוען אירועים…</p>';
    try {
      const [events, venues] = await Promise.all([Data.loadEvents(), Data.loadVenues()]);
      state.events = events;
      state.venues = venues;
      renderAreaOptions();
    } catch (ex) {
      console.error(ex);
      $("#list").innerHTML = "";
      const n = $("#notice");
      n.textContent = "לא הצלחנו לטעון את האירועים. רעננו את הדף.";
      n.hidden = false;
    }
    state.filter = defaultFilter();
    restoreArea(); // before readUrl: it checks the address as the visitor opened it
    readUrl();
    initPostForm();
    $("#contact-form").addEventListener("submit", onContactSubmit);
    initAuth();
    await Auth.init();
    // Back from Google: return to the posting screen.
    if (store.get("gather_after_login")) {
      store.set("gather_after_login", "");
      if (Auth.user()) location.hash = "#/post";
    }
    route();
  }

  boot();
})();
