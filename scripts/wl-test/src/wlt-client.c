/* wlt-client - testovaci okno xdg-shell (jednobarevna plocha s pruhy, bez fontu)
 * Pouziti: wlt-client [--touch] [--tablet] [--title T] [--app-id ID] [--size WxH] [--color RRGGBB] [--hstripes] [--solid] [--events]
 * --events vypisuje na stdout udalosti (configure, enter, button, key) pro kontrolu vstupu.
 * --hstripes: vodorovne pruhy pro rychly vodorovny pohyb (prejezd ploch). Svisle pruhy posunute
 * o ~100 px mezi snimky se v pulce bloku nahodou shoduji a detektor blikani by mezisnimek oznacil.
 * --solid: jen barva --color bez pruhu (obsah jako terminal nebo dokument).
 * --client-decorated: kompozitor nekresli zahlavi, klient nezada o zmenu velikosti.
 * --drag: stisk leveho tlacitka zada o presun okna se serialem stisku (jako zahlavi CSD).
 * --late-move: o presun zada az po uvolneni tlacitka se starym serialem (kompozitor ma odmitnout).
 * --popup: stisk otevre xdg_popup 200x150 ukotveny v miste kliknuti (vpravo dolu, preklopeni a posun povoleny),
 *   vypise "popup X Y" = poloha vuci geometrii okna, kterou kompozitor po omezeni na monitor pridelil. */
#define _GNU_SOURCE
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>
#include <xkbcommon/xkbcommon.h>
#include "xdg-shell-client-protocol.h"
#include "xdg-decoration-unstable-v1-client-protocol.h"
#include "tablet-v2-client-protocol.h"

static struct wl_compositor *compositor;
static struct wl_shm *shm;
static struct wl_seat *seat;
static struct xdg_wm_base *wm_base;
static struct zxdg_decoration_manager_v1 *deco_manager;
static struct zwp_tablet_manager_v2 *tablet_manager;
static struct wl_surface *surface;
static struct xdg_toplevel *toplevel;
static struct xkb_context *xkb;
static struct xkb_state *xkb_state;
static int width = 400, height = 300, pending_w, pending_h, running = 1, events, hstripes, solid, want_touch, want_tablet;
static uint32_t color = 0x3b82f6;
static double ptr_x, ptr_y;
static struct xdg_surface *main_xdg;
/* --crop N: the geometry of the maximized window leaves out N px on each side, like a maximized window of Wine,
 * which does not ask for a decoration either */
static int crop, is_maximized;
static struct xdg_popup *popup;
static struct wl_surface *popup_surface;

static void say(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static void say(const char *fmt, ...)
{
	if (!events)
		return;
	va_list ap;
	va_start(ap, fmt);
	vprintf(fmt, ap);
	va_end(ap);
	putchar('\n');
	fflush(stdout);
}

static void buffer_release(void *data, struct wl_buffer *buf)
{
	wl_buffer_destroy(buf);
}

static const struct wl_buffer_listener buffer_listener = { buffer_release };

static void draw(void)
{
	int stride = width * 4, size = stride * height;
	int fd = memfd_create("wlt-client", MFD_CLOEXEC);
	if (fd < 0 || ftruncate(fd, size) < 0)
		exit(1);
	uint32_t *px = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	if (px == MAP_FAILED)
		exit(1);
	/* svisle pruhy: pri tazeni okna je posun dobre videt i ve zmensenem snimku */
	uint32_t dark = solid ? color : (color >> 1) & 0x7f7f7f;
	for (int y = 0; y < height; y++)
		for (int x = 0; x < width; x++)
			px[y * width + x] = 0xff000000 | (((hstripes ? y : x) / 40) % 2 ? dark : color);
	munmap(px, size);
	struct wl_shm_pool *pool = wl_shm_create_pool(shm, fd, size);
	struct wl_buffer *buf = wl_shm_pool_create_buffer(pool, 0, width, height, stride, WL_SHM_FORMAT_XRGB8888);
	wl_shm_pool_destroy(pool);
	close(fd);
	wl_buffer_add_listener(buf, &buffer_listener, NULL);
	wl_surface_attach(surface, buf, 0, 0);
	wl_surface_damage_buffer(surface, 0, 0, width, height);
	if (crop && is_maximized)
		xdg_surface_set_window_geometry(main_xdg, crop, crop, width - 2 * crop, height - 2 * crop);
	wl_surface_commit(surface);
}

/* jednobarevny buffer pro popup */
static void fill(struct wl_surface *sf, int w, int h, uint32_t c)
{
	int stride = w * 4, size = stride * h;
	int fd = memfd_create("wlt-popup", MFD_CLOEXEC);
	if (fd < 0 || ftruncate(fd, size) < 0)
		exit(1);
	uint32_t *px = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	if (px == MAP_FAILED)
		exit(1);
	for (int i = 0; i < w * h; i++)
		px[i] = 0xff000000 | c;
	munmap(px, size);
	struct wl_shm_pool *pool = wl_shm_create_pool(shm, fd, size);
	struct wl_buffer *buf = wl_shm_pool_create_buffer(pool, 0, w, h, stride, WL_SHM_FORMAT_XRGB8888);
	wl_shm_pool_destroy(pool);
	close(fd);
	wl_buffer_add_listener(buf, &buffer_listener, NULL);
	wl_surface_attach(sf, buf, 0, 0);
	wl_surface_damage_buffer(sf, 0, 0, w, h);
	wl_surface_commit(sf);
}

static void popup_xdg_configure(void *data, struct xdg_surface *xs, uint32_t serial)
{
	xdg_surface_ack_configure(xs, serial);
	fill(popup_surface, 200, 150, 0xff8800);
}
static const struct xdg_surface_listener popup_xdg_listener = { popup_xdg_configure };
static void popup_configure(void *d, struct xdg_popup *p, int32_t x, int32_t y, int32_t w, int32_t h)
{
	say("popup %d %d", x, y);
}
static void popup_done(void *d, struct xdg_popup *p)
{
	say("popup done");
}
static void popup_repositioned(void *d, struct xdg_popup *p, uint32_t token) {}
static const struct xdg_popup_listener popup_listener = { popup_configure, popup_done, popup_repositioned };

static void open_popup(void)
{
	if (popup)
		return;
	struct xdg_positioner *pos = xdg_wm_base_create_positioner(wm_base);
	xdg_positioner_set_size(pos, 200, 150);
	xdg_positioner_set_anchor_rect(pos, (int)ptr_x, (int)ptr_y, 1, 1);
	xdg_positioner_set_anchor(pos, XDG_POSITIONER_ANCHOR_BOTTOM_RIGHT);
	xdg_positioner_set_gravity(pos, XDG_POSITIONER_GRAVITY_BOTTOM_RIGHT);
	xdg_positioner_set_constraint_adjustment(pos, XDG_POSITIONER_CONSTRAINT_ADJUSTMENT_FLIP_X
		| XDG_POSITIONER_CONSTRAINT_ADJUSTMENT_FLIP_Y | XDG_POSITIONER_CONSTRAINT_ADJUSTMENT_SLIDE_X
		| XDG_POSITIONER_CONSTRAINT_ADJUSTMENT_SLIDE_Y);
	popup_surface = wl_compositor_create_surface(compositor);
	struct xdg_surface *xs = xdg_wm_base_get_xdg_surface(wm_base, popup_surface);
	xdg_surface_add_listener(xs, &popup_xdg_listener, NULL);
	popup = xdg_surface_get_popup(xs, main_xdg, pos);
	xdg_popup_add_listener(popup, &popup_listener, NULL);
	xdg_positioner_destroy(pos);
	wl_surface_commit(popup_surface);
}

static void xdg_surface_configure(void *data, struct xdg_surface *xs, uint32_t serial)
{
	xdg_surface_ack_configure(xs, serial);
	if (pending_w > 0 && pending_h > 0) {
		width = pending_w;
		height = pending_h;
	}
	say("configure %d %d", width, height);
	draw();
}

static const struct xdg_surface_listener xdg_surface_listener = { xdg_surface_configure };

/* --dblmax: dvojklik do klientske casti = zadost o (od)maximalizaci jako zahlavi GTK/Firefoxu s vlastni dekoraci */
static int dblmax;
/* --maximized: asks for the maximized state before the window is shown, like Photoshop */
static int maximized;
/* --full-key: F12 enters full screen, the next F12 leaves it and asks for the maximized state at once, like Photoshop */
static int full_key, is_fullscreen;
static bool is_resizing;
static int drag, late_move, want_popup;
static uint32_t press_serial;
static uint32_t last_down;

static void tl_configure(void *data, struct xdg_toplevel *t, int32_t w, int32_t h, struct wl_array *states)
{
	pending_w = w;
	pending_h = h;
	is_maximized = 0;
	bool resizing = false;
	uint32_t *st;
	wl_array_for_each(st, states) {
		if (*st == XDG_TOPLEVEL_STATE_MAXIMIZED)
			is_maximized = 1;
		if (*st == XDG_TOPLEVEL_STATE_RESIZING)
			resizing = true;
	}
	if (resizing != is_resizing)
		say("resizing %d", resizing);
	is_resizing = resizing;
}

static void tl_close(void *data, struct xdg_toplevel *t)
{
	running = 0;
}

static void tl_bounds(void *data, struct xdg_toplevel *t, int32_t w, int32_t h) {}
static void tl_caps(void *data, struct xdg_toplevel *t, struct wl_array *caps) {}

static const struct xdg_toplevel_listener toplevel_listener = { tl_configure, tl_close, tl_bounds, tl_caps };

static void ping(void *data, struct xdg_wm_base *b, uint32_t serial)
{
	xdg_wm_base_pong(b, serial);
}

static const struct xdg_wm_base_listener wm_base_listener = { ping };

static void p_enter(void *d, struct wl_pointer *p, uint32_t s, struct wl_surface *sf, wl_fixed_t x, wl_fixed_t y)
{
	ptr_x = wl_fixed_to_double(x);
	ptr_y = wl_fixed_to_double(y);
	say("enter %d %d", wl_fixed_to_int(x), wl_fixed_to_int(y));
}
static void p_leave(void *d, struct wl_pointer *p, uint32_t s, struct wl_surface *sf) { say("leave"); }
static void p_motion(void *d, struct wl_pointer *p, uint32_t t, wl_fixed_t x, wl_fixed_t y)
{
	ptr_x = wl_fixed_to_double(x);
	ptr_y = wl_fixed_to_double(y);
}
static void p_button(void *d, struct wl_pointer *p, uint32_t s, uint32_t t, uint32_t b, uint32_t st)
{
	say("button %u %s", b, st ? "down" : "up");
	if (st == WL_POINTER_BUTTON_STATE_PRESSED)
		press_serial = s;
	if (want_popup && st == WL_POINTER_BUTTON_STATE_PRESSED)
		open_popup();
	if ((drag && st == WL_POINTER_BUTTON_STATE_PRESSED) || (late_move && st == WL_POINTER_BUTTON_STATE_RELEASED)) {
		say("request move");
		xdg_toplevel_move(toplevel, seat, press_serial);
	}
	if (dblmax && st == WL_POINTER_BUTTON_STATE_PRESSED) {
		if (last_down && t - last_down < 400) {
			say("request %s", is_maximized ? "unmaximize" : "maximize");
			if (is_maximized)
				xdg_toplevel_unset_maximized(toplevel);
			else
				xdg_toplevel_set_maximized(toplevel);
			last_down = 0;
		} else {
			last_down = t;
		}
	}
}
static void p_axis(void *d, struct wl_pointer *p, uint32_t t, uint32_t a, wl_fixed_t v) {}
static void p_frame(void *d, struct wl_pointer *p) {}
static void p_axis_source(void *d, struct wl_pointer *p, uint32_t s) {}
static void p_axis_stop(void *d, struct wl_pointer *p, uint32_t t, uint32_t a) {}
static void p_axis_discrete(void *d, struct wl_pointer *p, uint32_t a, int32_t v) { say("axis %u %d", a, v); }

static const struct wl_pointer_listener pointer_listener = {
	.enter = p_enter, .leave = p_leave, .motion = p_motion, .button = p_button, .axis = p_axis,
	.frame = p_frame, .axis_source = p_axis_source, .axis_stop = p_axis_stop, .axis_discrete = p_axis_discrete,
};

static void toggle_fullscreen(void)
{
	is_fullscreen = !is_fullscreen;
	if (is_fullscreen) {
		xdg_toplevel_unset_maximized(toplevel);
		xdg_toplevel_set_fullscreen(toplevel, NULL);
	} else {
		xdg_toplevel_unset_fullscreen(toplevel);
		xdg_toplevel_set_maximized(toplevel);
	}
}

static void k_keymap(void *d, struct wl_keyboard *k, uint32_t fmt, int fd, uint32_t size)
{
	char *map = mmap(NULL, size, PROT_READ, MAP_PRIVATE, fd, 0);
	close(fd);
	if (map == MAP_FAILED)
		return;
	struct xkb_keymap *km = xkb_keymap_new_from_string(xkb, map, XKB_KEYMAP_FORMAT_TEXT_V1, 0);
	munmap(map, size);
	if (!km)
		return;
	if (xkb_state)
		xkb_state_unref(xkb_state);
	xkb_state = xkb_state_new(km);
	xkb_keymap_unref(km);
	say("keymap");
}
static void k_enter(void *d, struct wl_keyboard *k, uint32_t s, struct wl_surface *sf, struct wl_array *keys)
{
	/* cas CLOCK_MONOTONIC v us: testy z nej pocitaji prodlevu zkratka -> zamereni */
	struct timespec ts;
	clock_gettime(CLOCK_MONOTONIC, &ts);
	say("focus %lld", (long long)ts.tv_sec * 1000000 + ts.tv_nsec / 1000);
}
static void k_leave(void *d, struct wl_keyboard *k, uint32_t s, struct wl_surface *sf) { say("unfocus"); }
static void k_key(void *d, struct wl_keyboard *k, uint32_t s, uint32_t t, uint32_t key, uint32_t st)
{
	char name[64] = "?";
	if (xkb_state)
		xkb_keysym_get_name(xkb_state_key_get_one_sym(xkb_state, key + 8), name, sizeof name);
	say("key %s %s", name, st ? "down" : "up");
	if (full_key && st && !strcmp(name, "F12"))
		toggle_fullscreen();
}
static void k_mods(void *d, struct wl_keyboard *k, uint32_t s, uint32_t dep, uint32_t lat, uint32_t lock, uint32_t grp)
{
	if (xkb_state)
		xkb_state_update_mask(xkb_state, dep, lat, lock, 0, 0, grp);
	/* aktivni modifikatory (Ctrl, Shift ...) pro zkratky z virtualni klavesnice */
	if (xkb_state && dep)
		say("mods%s%s%s%s", xkb_state_mod_name_is_active(xkb_state, XKB_MOD_NAME_SHIFT, XKB_STATE_MODS_EFFECTIVE) > 0 ? " shift" : "",
			xkb_state_mod_name_is_active(xkb_state, XKB_MOD_NAME_CTRL, XKB_STATE_MODS_EFFECTIVE) > 0 ? " ctrl" : "",
			xkb_state_mod_name_is_active(xkb_state, XKB_MOD_NAME_ALT, XKB_STATE_MODS_EFFECTIVE) > 0 ? " alt" : "",
			xkb_state_mod_name_is_active(xkb_state, XKB_MOD_NAME_LOGO, XKB_STATE_MODS_EFFECTIVE) > 0 ? " super" : "");
}
static void k_repeat(void *d, struct wl_keyboard *k, int32_t rate, int32_t delay) {}

static const struct wl_keyboard_listener keyboard_listener = { k_keymap, k_enter, k_leave, k_key, k_mods, k_repeat };

/* --touch: wl_touch (dotykova obrazovka), jinak klient dotyk neumi a kompozitor ho posila jako mys */
static void t_down(void *d, struct wl_touch *t, uint32_t serial, uint32_t time, struct wl_surface *sf, int32_t id,
		wl_fixed_t x, wl_fixed_t y)
{
	say("touch down %d %d %d", id, wl_fixed_to_int(x), wl_fixed_to_int(y));
}
static void t_up(void *d, struct wl_touch *t, uint32_t serial, uint32_t time, int32_t id) { say("touch up %d", id); }
static void t_motion(void *d, struct wl_touch *t, uint32_t time, int32_t id, wl_fixed_t x, wl_fixed_t y)
{
	say("touch motion %d %d %d", id, wl_fixed_to_int(x), wl_fixed_to_int(y));
}
static void t_frame(void *d, struct wl_touch *t) {}
static void t_cancel(void *d, struct wl_touch *t) { say("touch cancel"); }
static void t_shape(void *d, struct wl_touch *t, int32_t id, wl_fixed_t a, wl_fixed_t b) {}
static void t_orientation(void *d, struct wl_touch *t, int32_t id, wl_fixed_t o) {}
static const struct wl_touch_listener touch_listener = { t_down, t_up, t_motion, t_frame, t_cancel, t_shape,
	t_orientation };

/* --tablet: pero pres tablet-v2 (tlak, tlacitka pera), jinak ho kompozitor posila jako mys */
static void tt_type(void *d, struct zwp_tablet_tool_v2 *t, uint32_t type) {}
static void tt_serial(void *d, struct zwp_tablet_tool_v2 *t, uint32_t hi, uint32_t lo) {}
static void tt_wacom(void *d, struct zwp_tablet_tool_v2 *t, uint32_t hi, uint32_t lo) {}
static void tt_cap(void *d, struct zwp_tablet_tool_v2 *t, uint32_t cap) {}
static void tt_done(void *d, struct zwp_tablet_tool_v2 *t) {}
static void tt_removed(void *d, struct zwp_tablet_tool_v2 *t) {}
static void tt_in(void *d, struct zwp_tablet_tool_v2 *t, uint32_t serial, struct zwp_tablet_v2 *tab,
		struct wl_surface *sf)
{
	say("pen in");
}
static void tt_out(void *d, struct zwp_tablet_tool_v2 *t) { say("pen out"); }
static void tt_down(void *d, struct zwp_tablet_tool_v2 *t, uint32_t serial) { say("pen down"); }
static void tt_up(void *d, struct zwp_tablet_tool_v2 *t) { say("pen up"); }
static void tt_motion(void *d, struct zwp_tablet_tool_v2 *t, wl_fixed_t x, wl_fixed_t y)
{
	say("pen motion %d %d", wl_fixed_to_int(x), wl_fixed_to_int(y));
}
static void tt_pressure(void *d, struct zwp_tablet_tool_v2 *t, uint32_t p) { say("pen pressure %u", p); }
static void tt_distance(void *d, struct zwp_tablet_tool_v2 *t, uint32_t v) {}
static void tt_tilt(void *d, struct zwp_tablet_tool_v2 *t, wl_fixed_t x, wl_fixed_t y) {}
static void tt_rotation(void *d, struct zwp_tablet_tool_v2 *t, wl_fixed_t deg) {}
static void tt_slider(void *d, struct zwp_tablet_tool_v2 *t, int32_t pos) {}
static void tt_wheel(void *d, struct zwp_tablet_tool_v2 *t, wl_fixed_t deg, int32_t clicks) {}
static void tt_button(void *d, struct zwp_tablet_tool_v2 *t, uint32_t serial, uint32_t button, uint32_t state)
{
	say("pen button %u %s", button, state ? "down" : "up");
}
static void tt_frame(void *d, struct zwp_tablet_tool_v2 *t, uint32_t time) {}
static const struct zwp_tablet_tool_v2_listener tool_listener = {
	.type = tt_type, .hardware_serial = tt_serial, .hardware_id_wacom = tt_wacom, .capability = tt_cap,
	.done = tt_done, .removed = tt_removed, .proximity_in = tt_in, .proximity_out = tt_out, .down = tt_down,
	.up = tt_up, .motion = tt_motion, .pressure = tt_pressure, .distance = tt_distance, .tilt = tt_tilt,
	.rotation = tt_rotation, .slider = tt_slider, .wheel = tt_wheel, .button = tt_button, .frame = tt_frame,
};
static void ts_tablet(void *d, struct zwp_tablet_seat_v2 *s, struct zwp_tablet_v2 *t) {}
static void ts_tool(void *d, struct zwp_tablet_seat_v2 *s, struct zwp_tablet_tool_v2 *t)
{
	zwp_tablet_tool_v2_add_listener(t, &tool_listener, NULL);
}
static void ts_pad(void *d, struct zwp_tablet_seat_v2 *s, struct zwp_tablet_pad_v2 *p) {}
static const struct zwp_tablet_seat_v2_listener tablet_seat_listener = { ts_tablet, ts_tool, ts_pad };

/* ukazatel a klavesnice vzniknou az s prvnim (i virtualnim) zarizenim */
static void seat_caps(void *data, struct wl_seat *s, uint32_t caps)
{
	static struct wl_pointer *pointer;
	static struct wl_keyboard *keyboard;
	static struct wl_touch *touch;
	if ((caps & WL_SEAT_CAPABILITY_TOUCH) && !touch && want_touch) {
		touch = wl_seat_get_touch(s);
		wl_touch_add_listener(touch, &touch_listener, NULL);
	}
	if ((caps & WL_SEAT_CAPABILITY_POINTER) && !pointer) {
		pointer = wl_seat_get_pointer(s);
		wl_pointer_add_listener(pointer, &pointer_listener, NULL);
	}
	if ((caps & WL_SEAT_CAPABILITY_KEYBOARD) && !keyboard) {
		keyboard = wl_seat_get_keyboard(s);
		wl_keyboard_add_listener(keyboard, &keyboard_listener, NULL);
	}
}

static void seat_name(void *data, struct wl_seat *s, const char *name) {}

static const struct wl_seat_listener seat_listener = { seat_caps, seat_name };

static void global(void *data, struct wl_registry *reg, uint32_t name, const char *iface, uint32_t ver)
{
	if (!strcmp(iface, wl_compositor_interface.name))
		compositor = wl_registry_bind(reg, name, &wl_compositor_interface, 4);
	else if (!strcmp(iface, wl_shm_interface.name))
		shm = wl_registry_bind(reg, name, &wl_shm_interface, 1);
	else if (!strcmp(iface, wl_seat_interface.name) && !seat)
		seat = wl_registry_bind(reg, name, &wl_seat_interface, ver < 5 ? ver : 5);
	else if (!strcmp(iface, xdg_wm_base_interface.name))
		wm_base = wl_registry_bind(reg, name, &xdg_wm_base_interface, 1);
	else if (!strcmp(iface, zxdg_decoration_manager_v1_interface.name))
		deco_manager = wl_registry_bind(reg, name, &zxdg_decoration_manager_v1_interface, 1);
	else if (!strcmp(iface, zwp_tablet_manager_v2_interface.name) && want_tablet)
		tablet_manager = wl_registry_bind(reg, name, &zwp_tablet_manager_v2_interface, 1);
}

static void global_remove(void *data, struct wl_registry *reg, uint32_t name) {}

static const struct wl_registry_listener reg_listener = { global, global_remove };

int main(int argc, char **argv)
{
	const char *title = "wlt-client", *app_id = "wlt-client";
	bool client_decorated = false;
	for (int i = 1; i < argc; i++) {
		if (!strcmp(argv[i], "--events"))
			events = 1;
		else if (!strcmp(argv[i], "--touch"))
			want_touch = 1;
		else if (!strcmp(argv[i], "--tablet"))
			want_tablet = 1;
		else if (!strcmp(argv[i], "--hstripes"))
			hstripes = 1;
		else if (!strcmp(argv[i], "--solid"))
			solid = 1;
		else if (!strcmp(argv[i], "--client-decorated"))
			client_decorated = true;
		else if (!strcmp(argv[i], "--dblmax"))
			dblmax = 1;
		else if (!strcmp(argv[i], "--maximized"))
			maximized = 1;
		else if (!strcmp(argv[i], "--crop"))
			crop = atoi(argv[++i]);
		else if (!strcmp(argv[i], "--full-key"))
			full_key = 1;
		else if (!strcmp(argv[i], "--drag"))
			drag = 1;
		else if (!strcmp(argv[i], "--late-move"))
			late_move = 1;
		else if (!strcmp(argv[i], "--popup"))
			want_popup = 1;
		else if (i + 1 < argc && !strcmp(argv[i], "--title"))
			title = argv[++i];
		else if (i + 1 < argc && !strcmp(argv[i], "--app-id"))
			app_id = argv[++i];
		else if (i + 1 < argc && !strcmp(argv[i], "--size"))
			sscanf(argv[++i], "%dx%d", &width, &height);
		else if (i + 1 < argc && !strcmp(argv[i], "--color"))
			color = strtoul(argv[++i], NULL, 16);
		else {
			fprintf(stderr, "usage: wlt-client [--title T] [--app-id ID] [--size WxH] [--color RRGGBB] [--hstripes] [--solid] [--events]\n");
			return 2;
		}
	}
	struct wl_display *display = wl_display_connect(NULL);
	if (!display) {
		fprintf(stderr, "cannot connect to wayland display\n");
		return 1;
	}
	wl_registry_add_listener(wl_display_get_registry(display), &reg_listener, NULL);
	wl_display_roundtrip(display);
	if (!compositor || !shm || !wm_base) {
		fprintf(stderr, "compositor lacks wl_compositor/wl_shm/xdg_wm_base\n");
		return 1;
	}
	xkb = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
	xdg_wm_base_add_listener(wm_base, &wm_base_listener, NULL);
	if (seat)
		wl_seat_add_listener(seat, &seat_listener, NULL);
	if (seat && tablet_manager)
		zwp_tablet_seat_v2_add_listener(zwp_tablet_manager_v2_get_tablet_seat(tablet_manager, seat),
			&tablet_seat_listener, NULL);
	surface = wl_compositor_create_surface(compositor);
	struct xdg_surface *xs = xdg_wm_base_get_xdg_surface(wm_base, surface);
	xdg_surface_add_listener(xs, &xdg_surface_listener, NULL);
	main_xdg = xs;
	toplevel = xdg_surface_get_toplevel(xs);
	xdg_toplevel_add_listener(toplevel, &toplevel_listener, NULL);
	xdg_toplevel_set_title(toplevel, title);
	xdg_toplevel_set_app_id(toplevel, app_id);
	/* Výchozí testovací okno má záhlaví od kompozitoru. */
	if (deco_manager && !crop)
		zxdg_toplevel_decoration_v1_set_mode(
			zxdg_decoration_manager_v1_get_toplevel_decoration(deco_manager, toplevel),
			client_decorated ? ZXDG_TOPLEVEL_DECORATION_V1_MODE_CLIENT_SIDE
				: ZXDG_TOPLEVEL_DECORATION_V1_MODE_SERVER_SIDE);
	if (maximized)
		xdg_toplevel_set_maximized(toplevel);
	wl_surface_commit(surface);
	while (running && wl_display_dispatch(display) != -1)
		;
	wl_display_disconnect(display);
	return 0;
}
