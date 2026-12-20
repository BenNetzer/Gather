// Data layer: everything goes through the Gather backend API.
window.GatherData = (function () {
  const cfg = window.GATHER_CONFIG || {};

  function api(path, options) {
    return fetch(cfg.API_URL + path, Object.assign({ cache: "no-store" }, options));
  }

  // Safety net: drop duplicates that slipped through the pipeline.
  function dedupe(events) {
    const seen = new Set();
    return events.filter((e) => {
      const k = e.dedup_key || e.id;
      if (seen.has(k)) return false;
      seen.add(k);
      return true;
    });
  }

  async function loadEvents() {
    const res = await api("/api/events");
    if (!res.ok) throw new Error("API " + res.status);
    const rows = await res.json();
    rows.sort((a, b) => new Date(a.start_time) - new Date(b.start_time));
    return dedupe(rows);
  }

  async function loadVenues() {
    const res = await api("/api/venues");
    return res.ok ? res.json() : [];
  }

  // Resolves to { demo } — in demo mode the backend validates but stores nothing.
  async function post(path, body) {
    const res = await api(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error("API " + res.status + ": " + (await res.text()));
    return res.json();
  }

  const submitPrivate = (ev) => post("/api/events", ev);
  const submitContact = (msg) => post("/api/contact", msg);

  return { loadEvents, loadVenues, submitPrivate, submitContact };
})();
