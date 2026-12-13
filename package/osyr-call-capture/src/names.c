/* Names that decide what is never captured (capture.h): infrared cameras and private windows. */
#include <ctype.h>
#include <string.h>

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

/* Never shared as a window, never offered in the list: the secret windows and the call's own video window. */
int app_id_private(const char *app_id)
{
	static const char *const priv[] = {"osyr-secret", "falken-passwords", "osyr-call-video"};
	if (!app_id)
		return 0;
	for (size_t i = 0; i < sizeof priv / sizeof priv[0]; i++)
		if (!strcmp(app_id, priv[i]))
			return 1;
	return 0;
}


/* What blacks out a whole-screen share while it is mapped: the secret windows only. The call's own video window
 * (osyr-call-video) does not: it shows only what the people in the call already send to it (their own camera or
 * share), so a whole-screen share that includes it gives them nothing new. It stays private for window shares and
 * for the assistant's look (VIDEO-CALLS-PLAN 7.2, 13 Dec 2026). */
int app_id_blacks_screen(const char *app_id)
{
	return app_id_private(app_id) && strcmp(app_id, "osyr-call-video") != 0;
}
