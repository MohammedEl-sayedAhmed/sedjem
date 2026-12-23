// Loaded in the page's head without defer or async, so that it runs before the page is drawn and the other theme never
// shows. The theme chosen comes with the page (app/server.py, index); else the system's. A file, not a script in the
// page, because the page's Content-Security-Policy runs no inline script.
try { const d = document.documentElement; if (!d.dataset.theme && matchMedia("(prefers-color-scheme: dark)").matches) d.dataset.theme = "dark"; } catch (e) {}
