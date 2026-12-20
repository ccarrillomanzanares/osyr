/* falken-tabbar — the bar: a layer surface on the output of workspace 2, only while that workspace is on show. */
#ifndef FALKEN_TABBAR_BAR_H
#define FALKEN_TABBAR_BAR_H

#include <stdint.h>

struct bar_look {
	char font[128];
	uint32_t normal_bg, normal_fg, selected_bg, selected_fg; /* 0xRRGGBBAA */
};

/* -f FONT -N/-n/-S/-s RRGGBB (wmenu's options); anything else is refused: 0 or -1 */
int bar_look_parse(struct bar_look *look, int argc, char **argv);
/* Runs the bar until the session ends (0) or a fault (1) */
int bar_run(const struct bar_look *look);

#endif
