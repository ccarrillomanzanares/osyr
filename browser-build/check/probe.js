// (autoconfig: the first line of the file is skipped)
// Runs with chrome rights in a throwaway copy of the package: writes what the browser itself says to $OSYR_PROBE.
Services.obs.addObserver(async function probe(win) {
  Services.obs.removeObserver(probe, "browser-delayed-startup-finished");
  const { IOUtils, Localization } = win;   // (autoconfig's own scope has neither)
  const out = {};
  try {
    const { AppConstants } = ChromeUtils.importESModule("resource://gre/modules/AppConstants.sys.mjs");
    const info = Services.appinfo;
    out.appinfo = { name: info.name, vendor: info.vendor, version: info.version, buildID: info.appBuildID };
    out.build = {};
    for (const k of ["MOZ_OFFICIAL_BRANDING", "MOZ_REQUIRE_SIGNING", "MOZ_TELEMETRY_REPORTING", "MOZ_DATA_REPORTING",
                     "MOZ_CRASHREPORTER", "MOZ_UPDATER", "MOZ_NORMANDY", "MOZ_SERVICES_HEALTHREPORT",
                     "MOZ_SYSTEM_POLICIES", "MOZ_APP_VERSION_DISPLAY"]) {
      out.build[k] = AppConstants[k] ?? null;
    }
    out.ua = Cc["@mozilla.org/network/protocol;1?name=http"].getService(Ci.nsIHttpProtocolHandler).userAgent;
    out.dirs = {};
    for (const k of ["ProfD", "XREUserNativeManifests", "XRESysNativeManifests", "SysConfD", "XREAppDist"]) {
      try { out.dirs[k] = Services.dirsvc.get(k, Ci.nsIFile).path; } catch (e) { out.dirs[k] = String(e); }
    }
    out.prefs = {};
    for (const k of ["browser.preferences.moreFromMozilla", "browser.aboutwelcome.enabled", "identity.fxaccounts.enabled",
                     "xpinstall.signatures.required", "app.support.baseURL", "intl.locale.requested",
                     "browser.newtabpage.trainhopAddon.xpiBaseURL", "datareporting.healthreport.uploadEnabled",
                     "browser.tabs.warnOnClose", "browser.startup.page", "extensions.autoDisableScopes", "media.eme.enabled"]) {
      const t = Services.prefs.getPrefType(k);
      out.prefs[k] = t == 128 ? Services.prefs.getBoolPref(k) : t == 32 ? Services.prefs.getStringPref(k)
        : t == 64 ? Services.prefs.getIntPref(k) : null;
    }
    out.emeLocked = Services.prefs.prefIsLocked("media.eme.enabled");
    out.locales = { available: Services.locale.availableLocales, app: Services.locale.appLocalesAsBCP47 };
    const l10n = new Localization(["branding/brand.ftl", "browser/preferences/preferences.ftl",
                                   "browser/aboutDialog.ftl"], true);
    out.strings = {};
    for (const id of ["pane-general-title", "trademarkInfo", "aboutDialog-title"]) {
      const m = l10n.formatMessagesSync([{ id }])[0];
      out.strings[id] = m ? m.value || m.attributes?.[0]?.value : null;
    }
    out.policiesStatus = Services.policies.status;
    const { AddonManager } = ChromeUtils.importESModule("resource://gre/modules/AddonManager.sys.mjs");
    out.addons = (await AddonManager.getAddonsByTypes(["extension"])).map(a => ({
      id: a.id, version: a.version, active: a.isActive, userDisabled: a.userDisabled, appDisabled: a.appDisabled,
      signedState: a.signedState, scope: a.scope }));
    if (Services.env.get("OSYR_DEVTOOLS")) {   // is about:debugging really closed
      win.gBrowser.selectedTab = win.gBrowser.addTab("about:debugging", {
        triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal() });
      await new Promise(r => win.setTimeout(r, 4000));
      out.debugging = {
        devtoolsAllowed: Services.policies.isAllowed("devtools"),
        shown: win.gBrowser.selectedBrowser.browsingContext.currentWindowGlobal.documentURI.spec,
      };
    }
    const shot = Services.env.get("OSYR_SHOT");   // the new-tab page, which --screenshot does not capture
    if (shot) {
      win.gBrowser.selectedTab = win.gBrowser.addTab("about:newtab", {
        triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal() });
      await new Promise(r => win.setTimeout(r, 8000));
      const browser = win.gBrowser.selectedBrowser;
      const bitmap = await browser.browsingContext.currentWindowGlobal.drawSnapshot(null, 1, "white");
      const canvas = new win.OffscreenCanvas(bitmap.width, bitmap.height);
      canvas.getContext("2d").drawImage(bitmap, 0, 0);
      await IOUtils.write(shot, new Uint8Array(await (await canvas.convertToBlob()).arrayBuffer()));
      out.newtab = { title: browser.contentTitle, width: bitmap.width, height: bitmap.height };
    }
  } catch (e) {
    out.error = String(e) + " " + e.stack;
  }
  await IOUtils.writeJSON(Services.env.get("OSYR_PROBE"), out, { tmpPath: Services.env.get("OSYR_PROBE") + ".tmp" });
}, "browser-delayed-startup-finished");
