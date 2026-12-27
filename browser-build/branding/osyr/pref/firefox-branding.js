/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

// OSYR Browser's defaults (the file name is fixed by the build). Defaults only: policies and the person can change
// them. Loaded after browser/app/profile/firefox.js, so these win.

// The language is the computer's (the package carries en-US es-ES fr ca de it pt-PT)
pref("intl.locale.requested", "");

// No first-run or "what's new" pages
pref("startup.homepage_override_url", "");
pref("startup.homepage_welcome_url", "");
pref("startup.homepage_welcome_url.additional", "");
pref("browser.aboutwelcome.enabled", false);

// Extensions: signatures required (the build enforces it whatever this says). The ones shipped inside the browser's
// folder (browser/extensions/, scope "application" = 4) need none, start enabled, and are looked at on every start
pref("xpinstall.signatures.required", true);
pref("extensions.autoDisableScopes", 11);
pref("extensions.startupScanScopes", 4);

// The previous windows and tabs come back (the person can change it)
pref("browser.startup.page", 3);

// Help and feedback lead to OSYR's help, not to Mozilla's sites
pref("app.support.baseURL", "https://ccmai.org/osyr/help.html#");
pref("app.feedback.baseURL", "https://ccmai.org/osyr/help.html#");
pref("app.releaseNotesURL", "about:blank");
pref("app.releaseNotesURL.aboutDialog", "about:blank");

// No promotion of Mozilla's services and products
pref("browser.preferences.moreFromMozilla", false);
pref("browser.vpn_promo.enabled", false);
pref("browser.ipProtection.enabled", false);
pref("browser.promo.focus.enabled", false);
pref("browser.promo.pin.enabled", false);
pref("browser.contentblocking.report.hide_vpn_banner", true);
pref("browser.contentblocking.report.show_mobile_app", false);
pref("browser.contentblocking.report.monitor.enabled", false);
pref("identity.fxaccounts.enabled", false);
pref("signon.firefoxRelay.feature", "disabled");
pref("extensions.getAddons.showPane", false);
pref("extensions.htmlaboutaddons.recommendations.enabled", false);
pref("browser.discovery.enabled", false);
pref("messaging-system.askForFeedback", false);
pref("browser.newtabpage.activity-stream.asrouter.userprefs.cfr.addons", false);
pref("browser.newtabpage.activity-stream.asrouter.userprefs.cfr.features", false);
pref("browser.newtabpage.activity-stream.showSponsored", false);
pref("browser.newtabpage.activity-stream.showSponsoredTopSites", false);
pref("browser.newtabpage.activity-stream.feeds.section.topstories", false);
pref("browser.newtabpage.activity-stream.discoverystream.promoCard.visible", false);
pref("browser.urlbar.quicksuggest.enabled", false);
pref("browser.ml.chat.enabled", false);
// The new-tab page is not updated over the air (the updates carry Firefox artwork)
pref("browser.newtabpage.trainhopAddon.xpiBaseURL", "");

// No terms-of-use or data notice on first start (they are Mozilla's, and nothing is sent)
pref("termsofuse.bypassNotification", true);
pref("datareporting.policy.dataSubmissionPolicyBypassNotification", true);

// No data reporting, no studies
pref("datareporting.healthreport.uploadEnabled", false);
pref("datareporting.usage.uploadEnabled", false);
pref("datareporting.policy.dataSubmissionEnabled", false);
pref("app.shield.optoutstudies.enabled", false);
pref("app.normandy.enabled", false);

// No Encrypted Media Extensions at all: locked, so that no page or policy default turns them on
pref("media.eme.enabled", false, locked);
