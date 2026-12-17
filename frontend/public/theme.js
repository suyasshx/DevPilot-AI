// Applies the saved theme before first paint, so the page never flashes the wrong colors.
// A plain external file (not inline) so the dashboard's CSP can keep script-src 'self'.
(function () {
  var pref = 'system';
  try {
    pref = localStorage.getItem('devpilot.theme') || 'system';
  } catch (e) {
    /* storage blocked: follow the system */
  }
  var light = pref === 'light' || (pref === 'system' && window.matchMedia('(prefers-color-scheme: light)').matches);
  document.documentElement.setAttribute('data-theme', light ? 'light' : 'dark');
})();
