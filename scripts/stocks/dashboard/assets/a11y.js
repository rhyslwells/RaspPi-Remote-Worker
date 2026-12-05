// Dash 4 dropdowns name themselves from their selected value only (aria-labelledby on the button), which
// hides the visible label ("Hold for", "Stock"). Put the label first in that list so both are announced.
(function () {
  function bind() {
    document.querySelectorAll("label[for][id]").forEach(function (label) {
      var control = document.getElementById(label.getAttribute("for"));
      if (!control || !control.classList.contains("dash-dropdown")) return;
      var ids = (control.getAttribute("aria-labelledby") || "").split(" ").filter(Boolean);
      if (ids.indexOf(label.id) === -1) control.setAttribute("aria-labelledby", [label.id].concat(ids).join(" "));
    });
  }
  new MutationObserver(bind).observe(document.documentElement, { childList: true, subtree: true });
  document.addEventListener("DOMContentLoaded", bind);
})();

// The phone "Change choices" button opens a collapsed panel: say so (aria-expanded), and mark any table that
// scrolls sideways while more of it lies to the right, so a cut-off table is not mistaken for a complete one.
(function () {
  function sync() {
    document.querySelectorAll("button.ctl-toggle").forEach(function (button) {
      var panel = document.getElementById(button.id.replace(/-toggle$/, "-collapse"));  // s-toggle -> s-collapse
      if (!panel) return;
      button.setAttribute("aria-controls", panel.id);
      button.setAttribute("aria-expanded", panel.classList.contains("show") ? "true" : "false");
    });
    document.querySelectorAll(".table-responsive").forEach(function (box) {
      var more = box.scrollWidth - box.clientWidth - Math.abs(box.scrollLeft) > 2;
      if (box.classList.contains("has-more") !== more) box.classList.toggle("has-more", more);
    });
  }
  new MutationObserver(sync).observe(document.documentElement,
    { childList: true, subtree: true, attributes: true, attributeFilter: ["class"] });
  document.addEventListener("scroll", sync, true);
  window.addEventListener("resize", sync);
  document.addEventListener("DOMContentLoaded", sync);
})();
