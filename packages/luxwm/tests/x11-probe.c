/*
 * Testovaci X11 klient pro spravovana okna s typem (test_luxwm_protocols.py):
 *
 *   x11-probe TYP X Y W H RRGGBB [NAZEV]
 *
 * TYP je pripona _NET_WM_WINDOW_TYPE_* (NORMAL, POPUP_MENU, TOOLTIP, DND ...). Okno neni override-redirect,
 * ma pozadovanou polohu (USPosition) a jednobarevne pozadi. Po namapovani vypise "mapped" a bezi do zabiti.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <X11/Xatom.h>
#include <X11/Xlib.h>
#include <X11/Xutil.h>

int
main(int argc, char **argv)
{
	if (argc < 7) {
		fprintf(stderr, "usage: x11-probe TYPE X Y W H RRGGBB [NAME]\n");
		return 2;
	}
	Display *d = XOpenDisplay(NULL);
	if (!d) {
		fprintf(stderr, "no display\n");
		return 1;
	}
	int x = atoi(argv[2]), y = atoi(argv[3]), w = atoi(argv[4]), h = atoi(argv[5]);
	unsigned long color = strtoul(argv[6], NULL, 16);
	Window win = XCreateSimpleWindow(d, DefaultRootWindow(d), x, y, w, h, 0, 0, color);
	XStoreName(d, win, argc > 7 ? argv[7] : argv[1]);
	XClassHint cls = { argc > 7 ? argv[7] : argv[1], "X11Probe" };
	XSetClassHint(d, win, &cls);
	XSizeHints hints = { .flags = USPosition | PPosition, .x = x, .y = y };
	XSetWMNormalHints(d, win, &hints);
	char type[128];
	snprintf(type, sizeof(type), "_NET_WM_WINDOW_TYPE_%s", argv[1]);
	Atom value = XInternAtom(d, type, False);
	XChangeProperty(d, win, XInternAtom(d, "_NET_WM_WINDOW_TYPE", False), XA_ATOM, 32, PropModeReplace,
		(unsigned char *)&value, 1);
	XSelectInput(d, win, StructureNotifyMask | ExposureMask);
	XMapWindow(d, win);
	for (;;) {
		XEvent e;
		XNextEvent(d, &e);
		if (e.type == MapNotify) {
			printf("mapped\n");
			fflush(stdout);
		} else if (e.type == Expose) {
			XClearWindow(d, win);
		}
	}
}
