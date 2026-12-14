/*
 * pam_osyr_home.so — opens a person's encrypted home at login (docs/MULTIUSER-PLAN.md 2.3.2, section 6).
 *
 * SKELETON of M0: the entry points and the contract; every entry point returns PAM_IGNORE, so a stack that
 * lists the module behaves as without it. Package E writes the bodies.
 *
 * Contract (E implements, M2 places the lines in etc/pam.d/greetd and etc/pam.d/login, NEVER in sudo):
 *
 *   auth     optional  pam_osyr_home.so stash   after pam_faillock.so authsucc. Copies PAM_AUTHTOK into a
 *            buffer kept with pam_set_data("osyr_home_authtok", buf, cleanup); cleanup zeroes it
 *            (explicit_bzero) and frees it, on every path: a failed login, no session, pam_end.
 *            Returns PAM_IGNORE (it never decides a login).
 *   account  required  pam_osyr_home.so check   after pam_unix. Runs `osyr-homekey check`: PAM_SUCCESS when the
 *            helper answers ok, PAM_PERM_DENIED otherwise (a person whose key file is missing or damaged gets no
 *            desktop). The helper answers ok with "encrypted": false when there is nothing to open: a user
 *            outside osyr-people, or a home with no fscrypt policy and no key file (the USB stick, a machine
 *            updated from before v0.60); NO_KEYFILE only for an encrypted home whose key file is gone.
 *   session  required  pam_osyr_home.so open    after pam_systemd. Runs `osyr-homekey open` with the stashed
 *            password on its stdin (a pipe, one line), then drops the stash. On a refusal the session still
 *            opens (PAM_SUCCESS) and sets PAM env OSYR_HOME_LOCKED=1, so greetd/getty start
 *            `osyr-session --locked-home` from /usr (M2), never the home's own shell.
 *            pam_sm_close_session runs `osyr-homekey close` (PAM_SUCCESS whatever it says; sweep catches the rest).
 *   password                                     never listed for people (pam_deny for osyr-people, M2).
 *
 * Running the helper: fork + execve("/usr/lib/osyr/osyr-homekey", {..., command, NULL}) with a clean
 * environment {PATH=/usr/bin:/bin, PAM_USER=<user>, PAM_TYPE=<account|open_session|close_session>}; stdin a pipe
 * (the password for open, empty otherwise), stdout a pipe read up to 4 KiB (one JSON line: "ok" and "code"),
 * stderr /dev/null, fd 3 closed; waitpid with a timeout (60 s; argon2id takes ~2 s on the A8). The password is
 * never logged, never put in argv or the environment. pam_syslog lines carry the user and the code only.
 * No crypto here: the keys and their files are the helper's.
 */
#define PAM_SM_AUTH
#define PAM_SM_ACCOUNT
#define PAM_SM_SESSION
#define PAM_SM_PASSWORD

#include <security/pam_modules.h>
#include <security/pam_ext.h>

#define OSYR_HOMEKEY "/usr/lib/osyr/osyr-homekey"
#define OSYR_STASH_NAME "osyr_home_authtok"
#define OSYR_LOCKED_ENV "OSYR_HOME_LOCKED"

PAM_EXTERN int pam_sm_authenticate(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
	(void)pamh; (void)flags; (void)argc; (void)argv;
	return PAM_IGNORE;   /* E: "stash" */
}

PAM_EXTERN int pam_sm_setcred(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
	(void)pamh; (void)flags; (void)argc; (void)argv;
	return PAM_IGNORE;
}

PAM_EXTERN int pam_sm_acct_mgmt(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
	(void)pamh; (void)flags; (void)argc; (void)argv;
	return PAM_IGNORE;   /* E: "check" */
}

PAM_EXTERN int pam_sm_open_session(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
	(void)pamh; (void)flags; (void)argc; (void)argv;
	return PAM_IGNORE;   /* E: "open" */
}

PAM_EXTERN int pam_sm_close_session(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
	(void)pamh; (void)flags; (void)argc; (void)argv;
	return PAM_IGNORE;   /* E: "close" */
}

PAM_EXTERN int pam_sm_chauthtok(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
	(void)pamh; (void)flags; (void)argc; (void)argv;
	return PAM_IGNORE;   /* never changes a password: the helper does (osyr-homekey passwd) */
}
