// Accessibility menu: display preferences, saved in this browser only.
// Loaded in <head> so saved preferences apply before the first paint.
(function () {
  const KEY = "gather_a11y";
  const SIZES = [100, 125, 150, 200];
  const TOGGLES = ["contrast", "links", "spacing"];
  const root = document.documentElement;

  function load() {
    let saved = null;
    try { saved = JSON.parse(localStorage.getItem(KEY)); } catch (e) { /* ignore */ }
    const out = { text: 100 };
    if (saved && SIZES.includes(saved.text)) out.text = saved.text;
    TOGGLES.forEach((t) => { out[t] = !!(saved && saved[t] === true); });
    return out;
  }

  let prefs = load();

  function apply() {
    root.dataset.a11yText = String(prefs.text);
    TOGGLES.forEach((t) => root.classList.toggle("a11y-" + t, prefs[t]));
  }

  apply();

  document.addEventListener("DOMContentLoaded", () => {
    const $ = (sel) => document.querySelector(sel);
    const dialog = $("#a11y-dialog");
    const status = $("#a11y-status");
    const sizeInputs = Array.from(dialog.querySelectorAll('input[name="a11y-text"]'));
    const toggleInputs = Array.from(dialog.querySelectorAll("input[data-a11y]"));

    function sync() {
      sizeInputs.forEach((i) => { i.checked = Number(i.value) === prefs.text; });
      toggleInputs.forEach((i) => { i.checked = prefs[i.dataset.a11y]; });
    }

    function update() {
      apply();
      try { localStorage.setItem(KEY, JSON.stringify(prefs)); } catch (e) { /* ignore */ }
      // Text size changes the layout, so Leaflet maps must re-measure themselves.
      window.dispatchEvent(new Event("resize"));
    }

    sizeInputs.forEach((i) => i.addEventListener("change", () => {
      prefs.text = Number(i.value);
      status.textContent = "";
      update();
    }));
    toggleInputs.forEach((i) => i.addEventListener("change", () => {
      prefs[i.dataset.a11y] = i.checked;
      status.textContent = "";
      update();
    }));
    $("#a11y-reset").addEventListener("click", () => {
      prefs = { text: 100 };
      TOGGLES.forEach((t) => { prefs[t] = false; });
      update();
      sync();
      status.textContent = "ההגדרות אופסו.";
    });

    // A native modal <dialog> keeps focus inside, closes on Escape and returns focus to the button.
    $("#a11y-open").addEventListener("click", () => {
      status.textContent = "";
      sync();
      dialog.showModal();
    });
    $("#a11y-close").addEventListener("click", () => dialog.close());
    // The link changes the screen behind the dialog, so the dialog has to get out of the way.
    $("#a11y-statement-link").addEventListener("click", () => dialog.close());

    // The URL hash belongs to the router, so the skip link moves focus without changing it.
    $(".skip-link").addEventListener("click", (e) => {
      e.preventDefault();
      const main = $("#app");
      main.focus();
      main.scrollIntoView();
    });
  });
})();
