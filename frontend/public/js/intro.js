// A few seconds of brand intro each time a visitor enters the site. Add ?intro to replay.
(function () {
  const KEY = "gather_intro_seen";
  const replay = new URLSearchParams(location.search).has("intro");
  let seen = false;
  // sessionStorage lasts as long as the tab: a refresh or a return from Google sign-in does not replay it.
  try { seen = !!sessionStorage.getItem(KEY); } catch (e) { /* storage blocked: show it */ }
  // A link to a specific screen (an event, the contact form) goes straight there.
  if ((seen && !replay) || !["", "#", "#/"].includes(location.hash)) return;
  if (!window.HTMLDialogElement) return;

  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const dialog = document.createElement("dialog");
  dialog.className = "intro" + (still ? " intro-still" : "");
  dialog.setAttribute("aria-label", "ברוכים הבאים ל-Gather");
  dialog.innerHTML = `
    <button type="button" class="intro-skip">דילוג</button>
    <div class="intro-arches" aria-hidden="true">
      <span class="arch arch-tile"></span><span class="arch arch-pom"></span>
      <span class="arch arch-sun"></span><span class="arch arch-waves"></span>
    </div>
    <div class="intro-stage">
      <p class="intro-scene intro-one">ירושלים<br>לא נחה לרגע</p>
      <p class="intro-scene intro-two"><span>הופעות</span><span>תיאטרון</span><span>קולנוע</span><span>סדנאות</span></p>
      <div class="intro-scene intro-three">
        <p class="intro-brand" lang="en">Gather</p>
        <p class="intro-line">כל מה שקורה בעיר, במקום אחד.<br>בואו להרגיש בבית.</p>
        <button type="button" class="intro-go">גלו מה קורה</button>
      </div>
    </div>`;

  let timer = null;
  const close = () => dialog.close();
  dialog.addEventListener("close", () => { clearTimeout(timer); dialog.remove(); });
  dialog.querySelector(".intro-skip").addEventListener("click", close);
  dialog.querySelector(".intro-go").addEventListener("click", close);
  document.body.appendChild(dialog);
  dialog.showModal();
  try { sessionStorage.setItem(KEY, "1"); } catch (e) { /* ignore */ }
  // With reduced motion nothing moves or closes by itself.
  if (!still) timer = setTimeout(close, 7500);
})();
