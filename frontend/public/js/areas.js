// Neighborhood of an event. Events have no neighborhood field, so it is worked out in this order:
// a neighborhood named in the address, then a known street, then the nearest area by coordinates.
window.GatherAreas = (function () {
  // names: the neighborhood as written in an address. streets: addresses that imply it.
  // at: rough centre, used only when the text says nothing.
  const AREAS = [
    { name: "נחלאות", names: ["נחלאות"], streets: ["בצלאל"], at: [31.7815, 35.2115] },
    { name: "מחנה יהודה", names: ["מחנה יהודה"], streets: ["אגריפס"], at: [31.785, 35.212] },
    { name: "מרכז העיר", names: ["מרכז העיר", "מגרש הרוסים"], streets: ["המלך ג'ורג'", "בן יהודה", "שושן"], at: [31.7805, 35.22] },
    { name: "העיר העתיקה", names: ["העיר העתיקה", "שער יפו"], streets: [], at: [31.7765, 35.2295] },
    { name: "ממילא וימין משה", names: ["ממילא", "ימין משה"], streets: ["שמעא"], at: [31.7748, 35.2245] },
    { name: "אזור התחנה הראשונה", names: ["התחנה הראשונה"], streets: ["דוד רמז"], at: [31.7675, 35.2255] },
    { name: "טלביה", names: ["טלביה"], streets: ["רד\"ק"], at: [31.77, 35.2155] },
    { name: "רחביה", names: ["רחביה"], streets: [], at: [31.7745, 35.212] },
    { name: "המושבה הגרמנית", names: ["המושבה הגרמנית"], streets: ["עמק רפאים"], at: [31.7635, 35.22] },
    { name: "בקעה", names: ["בקעה"], streets: ["דרך בית לחם"], at: [31.7565, 35.2215] },
    { name: "תלפיות", names: ["תלפיות"], streets: ["הרכבים"], at: [31.7505, 35.2125] },
    { name: "גבעת רם", names: ["גבעת רם"], streets: [], at: [31.7745, 35.1975] },
    { name: "הר הצופים", names: ["הר הצופים"], streets: [], at: [31.793, 35.244] },
  ];
  const OTHER = "אחר";
  const MAX_KM = 0.9; // farther than this from every centre is "other"

  const plain = (s) => String(s || "").replace(/["'׳״]/g, "");
  const find = (text, key) => AREAS.find((a) => a[key].some((w) => text.includes(plain(w))));

  function nearest(lat, lng) {
    if (typeof lat !== "number" || typeof lng !== "number") return null;
    let best = null;
    let bestKm = MAX_KM;
    for (const a of AREAS) {
      // Around Jerusalem one degree is about 111 km north-south and 94.5 km east-west.
      const km = Math.hypot((lat - a.at[0]) * 111, (lng - a.at[1]) * 94.5);
      if (km < bestKm) { best = a; bestKm = km; }
    }
    return best;
  }

  function of(ev) {
    const address = plain(ev.address);
    const area = find(address, "names") || find(address, "streets") || nearest(ev.lat, ev.lng);
    return area ? area.name : OTHER;
  }

  return { of, names: AREAS.map((a) => a.name).concat(OTHER) };
})();
