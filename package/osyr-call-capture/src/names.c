/* Names that decide what is never captured (capture.h): infrared cameras and private windows. */
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>

#include "capture.h"

/* "IR", "infrared", "infra-red" as a word, in any case (osyr/camera.py's INFRARED) */
int name_infrared(const char *name)
{
	char tok[32];
	size_t n = 0;
	int prev_infra = 0;
	for (const char *p = name;; p++) {
		if (*p && isalnum((unsigned char)*p)) {
			if (n < sizeof tok - 1)
				tok[n++] = (char)tolower((unsigned char)*p);
			continue;
		}
		tok[n] = 0;
		if (n) {
			if (!strcmp(tok, "ir") || !strcmp(tok, "infrared") || (prev_infra && !strcmp(tok, "red")))
				return 1;
			prev_infra = !strcmp(tok, "infra") && *p == '-';
		}
		n = 0;
		if (!*p)
			return 0;
	}
}

/* Never shared as a window, never offered in the list: the secret windows, the call's own video window and its
 * control window (osyr-call: the check code, the keys). */
int app_id_private(const char *app_id)
{
	static const char *const priv[] = {"osyr-secret", "falken-passwords", "osyr-call-video", "osyr-call"};
	if (!app_id)
		return 0;
	for (size_t i = 0; i < sizeof priv / sizeof priv[0]; i++)
		if (!strcmp(app_id, priv[i]))
			return 1;
	return 0;
}


/* What blacks out a whole-screen share while it is mapped: the secret windows only. The call's own windows do not:
 * the video window shows only what the people in the call already send to it, and the control window, open the
 * whole call, shows the check code they see on their own screen too (blacking out for it would black out every
 * whole-screen share). Both stay private for window shares and for the assistant's look (VIDEO-CALLS-PLAN 7.2,
 * 13 Dec 2026). */
int app_id_blacks_screen(const char *app_id)
{
	return app_id_private(app_id) && strcmp(app_id, "osyr-call-video") != 0 && strcmp(app_id, "osyr-call") != 0;
}

/* --private-markers DIR (the password vault's runtime folder, osyr/passwords/onscreen.py): 1 while a shown.<pid>
 * marker of a live process is there (`osyr passwords show` has a password in a terminal), 0 when there is none or
 * the folder does not exist; 1 too when it exists but cannot be read (fail closed). Markers are never removed here. */
int markers_on(const char *dir)
{
	if (!dir)
		return 0;
	DIR *d = opendir(dir);
	if (!d)
		return errno == ENOENT || errno == ENOTDIR ? 0 : 1;
	int on = 0;
	struct dirent *e;
	while (!on && (e = readdir(d))) {
		if (strncmp(e->d_name, "shown.", 6))
			continue;
		char *end;
		errno = 0;
		long pid = strtol(e->d_name + 6, &end, 10);
		if (errno || *end || pid <= 0 || pid > 4194304)
			continue;
		if (kill((pid_t)pid, 0) == 0 || errno == EPERM)
			on = 1;
	}
	closedir(d);
	return on;
}
