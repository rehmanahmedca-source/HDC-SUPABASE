/* HDC ERP — core/theme.js: app-wide theme presets (light/dark/ocean/forest).

   One choice, stored in localStorage['hdc_theme'], drives data-theme on
   <html> for BOTH the legacy app (hdc.css) and the v2 shell (v2_app.html
   reads the same key), so picking a theme once themes the whole app.
   Bootstrap only knows light/dark, so ocean/forest map to light there.
*/
(function () {
    'use strict';

    var THEMES = ['light', 'dark', 'ocean', 'forest'];
    var ICONS = {
        light: 'fas fa-moon', dark: 'fas fa-sun',
        ocean: 'fas fa-water', forest: 'fas fa-leaf'
    };
    var sel = document.getElementById('themeSelect');
    var btn = document.getElementById('themeToggle');
    var icon = document.getElementById('themeIcon');

    function valid(t) { return THEMES.indexOf(t) >= 0 ? t : 'light'; }

    function applyTheme(t) {
        t = valid(t);
        document.documentElement.setAttribute('data-theme', t);
        document.documentElement.setAttribute(
            'data-bs-theme', t === 'dark' ? 'dark' : 'light');
        localStorage.setItem('hdc_theme', t);
        if (sel) sel.value = t;
        if (icon) icon.className = ICONS[t] || ICONS.light;
        if (btn) {
            btn.setAttribute('aria-pressed', t === 'dark' ? 'true' : 'false');
            btn.title = 'Theme: ' + t;
        }
    }

    applyTheme(localStorage.getItem('hdc_theme') || 'light');
    if (sel) {
        sel.addEventListener('change', function () { applyTheme(sel.value); });
    }
    if (btn) {
        btn.addEventListener('click', function () {
            var cur = document.documentElement.getAttribute('data-theme');
            var next = THEMES[(THEMES.indexOf(valid(cur)) + 1) % THEMES.length];
            applyTheme(next);
        });
    }
})();
