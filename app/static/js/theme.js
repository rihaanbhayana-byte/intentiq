// Runs before first paint (loaded without defer) so there is no flash of the wrong theme. Dark is the default.
(function () {
  var t = "dark";
  try { t = localStorage.getItem("iq_theme") || "dark"; } catch (e) {}
  document.documentElement.setAttribute("data-theme", t === "light" ? "light" : "dark");
})();
