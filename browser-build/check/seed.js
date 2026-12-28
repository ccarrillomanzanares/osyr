// (autoconfig: the first line of the file is skipped)
// Run by Mozilla's own build: puts in the profile what a person has, then quits cleanly.
Services.obs.addObserver(async function seed(win) {
  Services.obs.removeObserver(seed, "browser-delayed-startup-finished");
  const { IOUtils } = win;   // (autoconfig's own scope has neither)
  const result = Services.env.get("OSYR_PROBE"), out = {};
  const sleep = ms => new Promise(r => win.setTimeout(r, ms));   // (a bare nsITimer would be collected)
  try {
    const { PlacesUtils } = ChromeUtils.importESModule("resource://gre/modules/PlacesUtils.sys.mjs");
    const { AddonManager } = ChromeUtils.importESModule("resource://gre/modules/AddonManager.sys.mjs");
    await sleep(10000);   // the first start imports the default bookmarks, replacing what is there
    await PlacesUtils.bookmarks.insert({ parentGuid: PlacesUtils.bookmarks.toolbarGuid, title: "kept bookmark",
                                         url: "https://example.org/kept" });
    await PlacesUtils.history.insert({ url: "https://example.org/visited", visits: [{ date: new Date() }] });
    Services.cookies.add("example.org", "/", "kept", "cookie-value", false, false, false,
                         Date.now() + 86400e3 * 30, {}, Ci.nsICookie.SAMESITE_LAX, Ci.nsICookie.SCHEME_HTTPS);
    const login = Cc["@mozilla.org/login-manager/loginInfo;1"].createInstance(Ci.nsILoginInfo);
    login.init("https://example.org", "https://example.org", null, "kept-user", "kept-password", "u", "p");
    await Services.logins.addLoginAsync(login);
    for (const url of ["about:license", "about:robots"]) {
      win.gBrowser.addTab(url, { triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal() });
    }
    let addons = [];
    for (let i = 0; i < 60 && addons.length < 2; i++) {   // the two that the policy installs
      await sleep(500);
      addons = (await AddonManager.getAddonsByTypes(["extension"])).filter(a => a.isActive && a.scope == 1);
    }
    out.addons = addons.map(a => a.id);
    await sleep(3000);
  } catch (e) {
    out.error = String(e) + " " + e.stack;
  }
  await IOUtils.writeJSON(result, out, { tmpPath: result + ".tmp" });
  Services.startup.quit(Ci.nsIAppStartup.eAttemptQuit);
}, "browser-delayed-startup-finished");
