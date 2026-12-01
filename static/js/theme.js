/* Applies the saved theme before first paint (external file because the CSP forbids inline scripts). */
(function () {
    try {
        var t = localStorage.getItem('qp-theme');
        if (t !== 'light' && t !== 'dark') {
            t = (window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches) ? 'light' : 'dark';
        }
        document.documentElement.setAttribute('data-theme', t);
    } catch (e) {
        document.documentElement.setAttribute('data-theme', 'dark');
    }
})();
