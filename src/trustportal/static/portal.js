/* Dossier portal script: progressive enhancement only; every page is complete without it.
   Settle-in motion (GSAP core, deferred), Escape closes open menus, footnote targets take focus. */
(function () {
  "use strict";
  var d = document;

  d.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    var open = d.querySelectorAll("header details[open]");
    for (var i = 0; i < open.length; i++) {
      open[i].removeAttribute("open");
      var s = open[i].querySelector("summary");
      if (s && open[i].contains(d.activeElement)) s.focus();
    }
  });

  function focusTarget() {
    var id;
    try { id = decodeURIComponent(location.hash.slice(1)); } catch (e) { return; }      // a malformed % sequence is not an anchor
    var el = id && d.getElementById(id);
    if (!el) return;
    if (!el.hasAttribute("tabindex")) {
      el.setAttribute("tabindex", "-1");        // temporary: only so a footnote target can take focus
      el.addEventListener("blur", function () { el.removeAttribute("tabindex"); }, { once: true });
    }
    el.focus({ preventScroll: true });
  }
  window.addEventListener("hashchange", focusTarget);
  if (location.hash) focusTarget();            // deep link straight to a footnote

  var g = window.gsap;
  if (!g || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  g.from(".col h1, .col .stand", { y: 12, opacity: 0, duration: 0.7, ease: "power3.out", stagger: 0.1 });
  if (d.querySelector(".fwbar")) g.from(".fwbar i", { scaleX: 0, transformOrigin: "left center", duration: 0.9, ease: "power3.out", stagger: 0.03, delay: 0.25 });
  if (d.querySelector(".tally")) g.from(".tally i", { scaleY: 0, transformOrigin: "bottom", duration: 0.4, ease: "power2.out", stagger: 0.008, delay: 0.3 });
  if (d.querySelector(".meter i")) g.from(".meter i", { scaleX: 0, duration: 0.8, ease: "power3.out", delay: 0.3 });
})();
