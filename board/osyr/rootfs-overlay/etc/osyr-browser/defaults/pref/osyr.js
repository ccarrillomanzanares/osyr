// OSYR Browser's defaults that the policy file cannot set (docs/FIREFOX-MAIN-PLAN.md, stage 4b).
// The certificate dialog's "remember this decision": never, unless the person changes it in the dialog (0 never,
// 1 always, 2 for the session, which is Mozilla's default). The Preferences policy refuses this name.
// It is the box's starting value only: a dialog closed without an answer is remembered as "no certificate" for the
// site until the browser restarts (the browser's own code, docs/SECURITY.md 13b).
pref("security.client_auth_certificate_default_remember_setting", 0);
// The vault's module stays in the browser's main process, the one the vault answers (docs/SECURITY.md 13b). The
// policy engine refuses this name, so it is locked here.
pref("security.utility_pkcs11_module_process.enabled", false, locked);
