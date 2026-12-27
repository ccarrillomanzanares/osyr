// (autoconfig: the first line of the file is skipped)
// Run by OSYR Browser on the same profile: what is still there.
Services.obs.addObserver(async function reopen(win) {
  Services.obs.removeObserver(reopen, "browser-delayed-startup-finished");
  const { IOUtils } = win;   // (autoconfig's own scope has neither)
  const result = Services.env.get("OSYR_PROBE"), out = {};
  const sleep = ms => new Promise(r => win.setTimeout(r, ms));   // (a bare nsITimer would be collected)
  try {
    const { PlacesUtils } = ChromeUtils.importESModule("resource://gre/modules/PlacesUtils.sys.mjs");
    const { AddonManager } = ChromeUtils.importESModule("resource://gre/modules/AddonManager.sys.mjs");
    await sleep(8000);
    if (Services.env.get("OSYR_VERIFY")) {   // what the browser does by itself once a day
      const { XPIExports } = ChromeUtils.importESModule("resource://gre/modules/addons/XPIExports.sys.mjs");
      await XPIExports.XPIDatabase.verifySignatures();
      await sleep(3000);
    }
    out.bookmark = !!(await PlacesUtils.bookmarks.fetch({ url: "https://example.org/kept" }));
    out.history = !!(await PlacesUtils.history.fetch("https://example.org/visited"));
    out.cookie = Services.cookies.cookies.some(c => c.name == "kept" && c.value == "cookie-value");
    out.login = (await Services.logins.getAllLogins()).some(l => l.username == "kept-user" && l.password == "kept-password");
    out.tabs = [];
    for (const w of Services.wm.getEnumerator("navigator:browser")) {
      out.tabs.push(...w.gBrowser.tabs.map(t => t.linkedBrowser.currentURI.spec));
    }
    out.addons = (await AddonManager.getAddonsByTypes(["extension"])).map(a => ({
      id: a.id, version: a.version, active: a.isActive, appDisabled: a.appDisabled, signedState: a.signedState,
      scope: a.scope }));
  } catch (e) {
    out.error = String(e) + " " + e.stack;
  }
  await IOUtils.writeJSON(result, out, { tmpPath: result + ".tmp" });
  Services.startup.quit(Ci.nsIAppStartup.eAttemptQuit);
}, "browser-delayed-startup-finished");
