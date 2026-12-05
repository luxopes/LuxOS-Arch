/*
 * Testovaci X11 klient pro spravovana okna s typem (test_luxwm_protocols.py):
 *
 *   x11-probe TYP X Y W H RRGGBB [NAZEV [STRUT_DOLE]]
 *
 * TYP je pripona _NET_WM_WINDOW_TYPE_* (NORMAL, POPUP_MENU, TOOLTIP, DND, DOCK ...). Okno neni override-redirect,
 * ma pozadovanou polohu (USPosition) a jednobarevne pozadi. STRUT_DOLE > 0 vyhradi spodni okraj korene
 * (_NET_WM_STRUT_PARTIAL pres celou sirku okna). Po namapovani vypise "mapped" a bezi do zabiti.
 *
 *   x11-probe STACKING
 *
 * vypise nazvy namapovanych oken korene v poradi X (XQueryTree, odspodu nahoru) a skonci.
 *
 * TYP FLIP_OR / FLIP_MANAGED: okno se namapuje jako spravovane / override-redirect, po 0,8 s se skryje,
 * prepne priznak override-redirect a ukaze znovu (vypise "remapped").
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <X11/Xatom.h>
#include <X11/Xlib.h>
#include <X11/Xutil.h>

static int
stacking(Display *d)
{
	Window root, parent, *kids = NULL;
	unsigned int n = 0;
	XQueryTree(d, DefaultRootWindow(d), &root, &parent, &kids, &n);
	for (unsigned int i = 0; i < n; i++) {
		XWindowAttributes a;
		char *name = NULL;
		if (XGetWindowAttributes(d, kids[i], &a) && a.map_state == IsViewable && XFetchName(d, kids[i], &name) && name) {
			printf("%s ", name);
			XFree(name);
		}
	}
	printf("\n");
	XFree(kids);
	return 0;
}

int
main(int argc, char **argv)
{
	if (argc == 2 && !strcmp(argv[1], "STACKING")) {
		Display *d = XOpenDisplay(NULL);
		return d ? stacking(d) : 1;
	}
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
	int flip = !strcmp(argv[1], "FLIP_OR") ? 1 : !strcmp(argv[1], "FLIP_MANAGED") ? 2 : 0;
	if (flip == 2) {
		XSetWindowAttributes attr = { .override_redirect = True };
		XChangeWindowAttributes(d, win, CWOverrideRedirect, &attr);
	}
	char type[128];
	snprintf(type, sizeof(type), "_NET_WM_WINDOW_TYPE_%s", flip ? "NORMAL" : argv[1]);
	Atom value = XInternAtom(d, type, False);
	XChangeProperty(d, win, XInternAtom(d, "_NET_WM_WINDOW_TYPE", False), XA_ATOM, 32, PropModeReplace,
		(unsigned char *)&value, 1);
	if (argc > 8 && atoi(argv[8]) > 0) {
		long strut[12] = { 0 };
		strut[3] = atoi(argv[8]);	/* bottom */
		strut[10] = x;			/* bottom_start_x */
		strut[11] = x + w - 1;		/* bottom_end_x */
		XChangeProperty(d, win, XInternAtom(d, "_NET_WM_STRUT_PARTIAL", False), XA_CARDINAL, 32,
			PropModeReplace, (unsigned char *)strut, 12);
	}
	XSelectInput(d, win, StructureNotifyMask | ExposureMask);
	XMapWindow(d, win);
	int maps = 0;
	for (;;) {
		XEvent e;
		if (flip && maps == 1 && !XPending(d)) {
			/* po prvnim namapovani: skryt, prepnout override-redirect, ukazat */
			XFlush(d);
			usleep(800000);
			XUnmapWindow(d, win);
			XSync(d, False);
			usleep(300000);
			XSetWindowAttributes attr = { .override_redirect = flip == 1 };
			XChangeWindowAttributes(d, win, CWOverrideRedirect, &attr);
			XMapWindow(d, win);
			XFlush(d);
			maps++;
		}
		XNextEvent(d, &e);
		if (e.type == MapNotify) {
			printf(maps++ ? "remapped\n" : "mapped\n");
			fflush(stdout);
		} else if (e.type == Expose) {
			XClearWindow(d, win);
		}
	}
}
