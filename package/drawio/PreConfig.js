/**
 * OSYR (package/drawio): draw.io as the editor of Falken's Diagrams, offline. Loaded by js/bootstrap.js before
 * js/app.min.js, in place of the release's own PreConfig.js. The page is served on 127.0.0.1 by the Diagrams
 * application's helper (apps/diagrams/diagrams_editor.py), which also sends a Content-Security-Policy that lets
 * it load and connect to nothing but itself; these settings keep the editor from trying.
 */
window.DRAWIO_PUBLIC_BUILD = true;
window.EXPORT_URL = null;            // no export server: PDF goes through printing, PNG and SVG are drawn here
window.DRAWIO_BASE_URL = null;
window.DRAWIO_VIEWER_URL = null;
window.DRAWIO_LIGHTBOX_URL = null;
window.DRAW_MATH_URL = 'math4/es5';  // MathJax, from these files
window.DRAWIO_CONFIG = null;
urlParams['sync'] = 'manual';
urlParams['pwa'] = '0';              // no service worker
urlParams['plugins'] = '0';          // no plugins
urlParams['stealth'] = '1';          // nothing that needs a web service
urlParams['lockdown'] = '1';
urlParams['gapi'] = '0';             // no Google Drive, OneDrive, Dropbox, GitHub, GitLab or Trello
urlParams['od'] = '0';
urlParams['db'] = '0';
urlParams['gh'] = '0';
urlParams['gl'] = '0';
urlParams['tr'] = '0';
