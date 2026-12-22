/* Dotykove obrazovky a gesta (tablety, notebooky 2v1, dotykove monitory - jako LuxOS 1.0.5 na X11).
 *
 * Prst na klientovi, ktery ma wl_touch (GTK, Firefox, Qt, XWayland), je skutecny dotyk: posouvani stranek,
 * pretahovani, priblizeni dvema prsty si dela aplikace sama. Jinde (zahlavi a tlacitka oken, plocha, klient bez
 * dotyku) prst funguje jako leve tlacitko mysi - ukazatel skoci na prst. Okno s vlastnim zahlavim tazene prstem
 * (xdg_toplevel.move) jede za prstem. Pri dotyku se ukazatel schova, ukaze ho az mys.
 *
 * Gesta jako Touchegg v 1.0.5 (luxos-desktop files/touch/touchegg.conf), akce vybira politika (LUXCOMP_EV_GESTURE):
 *   3 a vic prstu na obrazovce: klienti dostanou wl_touch.cancel, po zvednuti prstu tah nahoru/dolu/do stran
 *   nebo stazeni/roztazeni; 2 prsty kratce klepnout = prave tlacitko (kontextova nabidka) uprostred mezi prsty;
 *   touchpad: tah a stazeni 3 a vic prsty (1-2 prsty jsou posouvani a priblizeni v aplikacich).
 * Dotykova obrazovka patri vestavenemu displeji (eDP, LVDS, DSI) nebo vystupu, ktery hlasi udev (output_name);
 * jinak cele plose. */
#define _GNU_SOURCE
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <wlr/types/wlr_cursor.h>
#include <wlr/types/wlr_input_device.h>
#include <wlr/types/wlr_output_layout.h>
#include <wlr/types/wlr_pointer.h>
#include <wlr/types/wlr_scene.h>
#include <wlr/types/wlr_seat.h>
#include <wlr/types/wlr_touch.h>
#include <wlr/util/log.h>
#include <linux/input-event-codes.h>
#include "internal.h"

#define MAX_POINTS 10
#define GESTURE_FINGERS 3	/* od tolika prstu na obrazovce je to gesto, ne dotyk v aplikaci */
#define SWIPE_MIN 60.0		/* px prumerneho posunu prstu pro tah */
#define PINCH_IN 0.65		/* rozestup prstu klesl pod tento podil = stazeni */
#define PINCH_OUT 1.5
#define TAP_MS 350		/* klepnuti dvema prsty: oba prsty dole a nahore do te doby */
#define TAP_MOVE 16.0		/* ... a zadny se nepohnul o vic */
#define PAD_SWIPE_MIN 40.0	/* touchpad: soucet posunu (jednotky libinput) */

enum point_mode {
	P_CLIENT,		/* wl_touch klientovi */
	P_POINTER,		/* jako leve tlacitko mysi */
	P_GESTURE,		/* soucast gesta (klientovi uz zrusene) */
	P_IGNORED,		/* dalsi prst mimo klienta, kdyz uz jeden ukazatel ridi */
};

struct point {
	bool used;
	int32_t id;
	enum point_mode mode;
	double x, y;			/* soucasna poloha v rozlozeni */
	double down_x, down_y;		/* pri dotyku */
	double gx, gy;			/* pri zacatku gesta (nebo pri dotyku, pokud prst prisel az pak) */
	/* klient: buffer povrchu pri dotyku, souradnice jsou vuci jeho soucasne poloze (jako held v input.c) */
	struct wlr_scene_buffer *buffer;
	double offset_x, offset_y;
	struct wl_listener buffer_destroy;
	int64_t view_id;		/* okno pod prstem (0 = vrstva, plocha) */
	bool focus_press;		/* prvni prst: politika dostala stisk (fokus, zvednuti okna) */
	int part;
};

struct touch_dev {
	struct wl_list link;
	struct wlr_input_device *dev;
	struct wl_listener destroy;
};

static struct {
	struct point p[MAX_POINTS];
	int pointer;			/* index prstu, ktery ridi ukazatel, -1 = zadny */
	bool gesture;
	int gesture_fingers;
	double spread0, spread1;	/* rozestup prstu na zacatku gesta a pri prvnim zvednuti */
	bool spread_measured;
	double sum_dx, sum_dy;		/* posun zvednutych prstu gesta */
	int lifted;
	/* sekvence od prvniho prstu do zvednuti posledniho: klepnuti dvema prsty */
	uint32_t seq_start;
	int seq_max;
	bool seq_moved;
	double tap_x, tap_y;
	int kind;			/* LUXCOMP_INPUT_KIND_* naposledy pouzity */
	struct wl_list devices;
	int n_devices;
	bool test_caps;			/* luxcomp_test_touch: dotyk bez zarizeni */
	/* touchpad */
	int pad_fingers;
	double pad_dx, pad_dy, pad_scale;
	bool pad_pinch;
	struct wl_listener down, up, motion, cancel, frame,
		swipe_begin, swipe_update, swipe_end, pinch_begin, pinch_update, pinch_end;
} t;

static uint32_t
now_ms(void)
{
	struct timespec ts;
	clock_gettime(CLOCK_MONOTONIC, &ts);
	return (uint32_t)(ts.tv_sec * 1000 + ts.tv_nsec / 1000000);
}

void
touch_input_kind(int kind)
{
	if (kind != t.kind) {
		t.kind = kind;
		emit(LUXCOMP_EV_INPUT_KIND, 0, kind, 0, 0);
	}
}

static void
update_caps(void)
{
	uint32_t caps = WL_SEAT_CAPABILITY_POINTER | WL_SEAT_CAPABILITY_KEYBOARD;
	if (t.n_devices > 0 || t.test_caps) {
		caps |= WL_SEAT_CAPABILITY_TOUCH;
	}
	wlr_seat_set_capabilities(comp.seat, caps);
}

/* ---- prsty ---- */

static struct point *
point_get(int32_t id)
{
	for (int i = 0; i < MAX_POINTS; i++) {
		if (t.p[i].used && t.p[i].id == id) {
			return &t.p[i];
		}
	}
	return NULL;
}

static int
points_down(void)
{
	int n = 0;
	for (int i = 0; i < MAX_POINTS; i++) {
		n += t.p[i].used;
	}
	return n;
}

static void
buffer_destroyed(struct wl_listener *listener, void *data)
{
	struct point *p = wl_container_of(listener, p, buffer_destroy);
	wl_list_remove(&p->buffer_destroy.link);
	p->buffer = NULL;
}

static void
point_set_buffer(struct point *p, struct wlr_scene_buffer *buffer)
{
	if (p->buffer) {
		wl_list_remove(&p->buffer_destroy.link);
		p->buffer = NULL;
	}
	if (buffer) {
		p->buffer = buffer;
		p->buffer_destroy.notify = buffer_destroyed;
		wl_signal_add(&buffer->node.events.destroy, &p->buffer_destroy);
	}
}

static void
point_free(struct point *p)
{
	point_set_buffer(p, NULL);
	if (t.pointer >= 0 && &t.p[t.pointer] == p) {
		t.pointer = -1;
	}
	p->used = false;
}

/* Klientum s prsty na obrazovce dotyk zrusit (gesto, tazeni okna) */
static void
cancel_client(struct point *p)
{
	struct wlr_touch_point *tp = wlr_seat_touch_get_point(comp.seat, p->id);
	if (tp && tp->client) {
		struct wlr_seat_client *sc = tp->client;
		wlr_seat_touch_notify_cancel(comp.seat, sc);
		/* ostatni prsty tehoz klienta zrusil cancel taky */
		for (int i = 0; i < MAX_POINTS; i++) {
			if (t.p[i].used && t.p[i].mode == P_CLIENT
					&& !wlr_seat_touch_get_point(comp.seat, t.p[i].id)) {
				t.p[i].mode = P_GESTURE;
			}
		}
	}
	if (p->mode == P_CLIENT) {
		p->mode = P_GESTURE;
	}
}

static void
end_focus_press(struct point *p)
{
	if (p->focus_press) {
		p->focus_press = false;
		emit(LUXCOMP_EV_BUTTON, p->view_id, BTN_LEFT, 0, p->part);
	}
}

void
touch_cancel_for_lock(void)
{
	for (int i = 0; i < MAX_POINTS; i++) {
		struct point *p = &t.p[i];
		if (!p->used) {
			continue;
		}
		if (p->mode == P_CLIENT) {
			cancel_client(p);
		} else if (p->mode == P_POINTER) {
			input_emulate_cancel(now_ms());
		}
		end_focus_press(p);
		point_free(p);
	}
	t.gesture = false;
}

static double
spread(double *cx_out, double *cy_out)
{
	double cx = 0, cy = 0, d = 0;
	int n = 0;
	for (int i = 0; i < MAX_POINTS; i++) {
		if (t.p[i].used) {
			cx += t.p[i].x;
			cy += t.p[i].y;
			n++;
		}
	}
	if (!n) {
		return 0;
	}
	cx /= n;
	cy /= n;
	for (int i = 0; i < MAX_POINTS; i++) {
		if (t.p[i].used) {
			d += hypot(t.p[i].x - cx, t.p[i].y - cy);
		}
	}
	if (cx_out) {
		*cx_out = cx;
		*cy_out = cy;
	}
	return d / n;
}

static void
gesture_begin(uint32_t time)
{
	t.gesture = true;
	t.gesture_fingers = 0;
	t.spread_measured = false;
	t.sum_dx = t.sum_dy = 0;
	t.lifted = 0;
	for (int i = 0; i < MAX_POINTS; i++) {
		struct point *p = &t.p[i];
		if (!p->used) {
			continue;
		}
		end_focus_press(p);
		if (p->mode == P_CLIENT) {
			cancel_client(p);
		} else if (p->mode == P_POINTER) {
			input_emulate_cancel(time);
			t.pointer = -1;
		}
		p->mode = P_GESTURE;
		p->gx = p->x;
		p->gy = p->y;
		t.gesture_fingers++;
	}
	t.spread0 = spread(NULL, NULL);
}

static int
direction(double dx, double dy)
{
	if (fabs(dx) >= fabs(dy)) {
		return dx < 0 ? LUXCOMP_DIR_LEFT : LUXCOMP_DIR_RIGHT;
	}
	return dy < 0 ? LUXCOMP_DIR_UP : LUXCOMP_DIR_DOWN;
}

static void
gesture_end(void)
{
	t.gesture = false;
	int n = t.lifted > 0 ? t.lifted : 1;
	double dx = t.sum_dx / n, dy = t.sum_dy / n;
	if (t.spread0 > 30 && t.spread1 < t.spread0 * PINCH_IN) {
		emit(LUXCOMP_EV_GESTURE, 0, LUXCOMP_GESTURE_PINCH, t.gesture_fingers, LUXCOMP_DIR_IN);
	} else if (t.spread0 > 0 && t.spread1 > t.spread0 * PINCH_OUT) {
		emit(LUXCOMP_EV_GESTURE, 0, LUXCOMP_GESTURE_PINCH, t.gesture_fingers, LUXCOMP_DIR_OUT);
	} else if (hypot(dx, dy) >= SWIPE_MIN) {
		emit(LUXCOMP_EV_GESTURE, 0, LUXCOMP_GESTURE_SWIPE, t.gesture_fingers, direction(dx, dy));
	}
}

static void
touch_down_at(uint32_t time, int32_t id, double x, double y)
{
	idle_activity();
	if (tablet_pen_near()) {
		/* pero u obrazovky: dotyk je dlan polozena pri psani */
		return;
	}
	input_pressed();
	cursor_hide_for_touch();
	touch_input_kind(LUXCOMP_INPUT_KIND_TOUCH);
	struct point *p = point_get(id);
	if (p) {
		/* stejne id bez zvednuti (ztracena udalost): stary prst zahodit */
		point_free(p);
	}
	int n = points_down();
	if (n >= MAX_POINTS) {
		return;
	}
	for (int i = 0; i < MAX_POINTS; i++) {
		if (!t.p[i].used) {
			p = &t.p[i];
			break;
		}
	}
	memset(p, 0, sizeof(*p));
	p->used = true;
	p->id = id;
	p->x = p->down_x = p->gx = x;
	p->y = p->down_y = p->gy = y;

	if (n == 0) {
		t.seq_start = time;
		t.seq_max = 0;
		t.seq_moved = false;
		t.tap_x = t.tap_y = 0;
	}
	t.seq_max = n + 1 > t.seq_max ? n + 1 : t.seq_max;
	t.tap_x += x;
	t.tap_y += y;

	if (t.gesture) {
		p->mode = P_GESTURE;
		t.gesture_fingers++;
		return;
	}
	/* na zamcene obrazovce gesta nejsou */
	if (n + 1 >= GESTURE_FINGERS && !comp.locked && comp.grab == GRAB_NONE) {
		gesture_begin(time);
		return;
	}

	struct view *v;
	struct layer *l;
	struct wlr_surface *surface;
	struct wlr_scene_buffer *buffer;
	double sx, sy;
	int part = input_hit_test(x, y, &v, &l, &surface, &sx, &sy, &buffer);
	p->view_id = v ? v->id : 0;
	p->part = part;
	if (surface && buffer && (part == LUXCOMP_PART_CLIENT || part == LUXCOMP_PART_LAYER)
			&& wlr_surface_accepts_touch(surface, comp.seat)) {
		p->mode = P_CLIENT;
		int nx, ny;
		wlr_scene_node_coords(&buffer->node, &nx, &ny);
		p->offset_x = sx - (x - nx);
		p->offset_y = sy - (y - ny);
		point_set_buffer(p, buffer);
		if (n == 0) {
			/* fokus a zvednuti okna jako po kliknuti */
			input_press_focus(v, l);
			p->focus_press = true;
			emit(LUXCOMP_EV_BUTTON, p->view_id, BTN_LEFT, 1, part);
		}
		wlr_seat_touch_notify_down(comp.seat, surface, time, id, sx, sy);
		return;
	}
	if (t.pointer < 0) {
		p->mode = P_POINTER;
		t.pointer = p - t.p;
		input_emulate_motion(time, x, y);
		input_emulate_button(time, BTN_LEFT, true);
		return;
	}
	p->mode = P_IGNORED;
}

static void
touch_motion_at(uint32_t time, int32_t id, double x, double y)
{
	struct point *p = point_get(id);
	if (!p) {
		return;
	}
	p->x = x;
	p->y = y;
	if (hypot(x - p->down_x, y - p->down_y) > TAP_MOVE) {
		t.seq_moved = true;
	}
	switch (p->mode) {
	case P_CLIENT:
		if (p->buffer) {
			int nx, ny;
			wlr_scene_node_coords(&p->buffer->node, &nx, &ny);
			wlr_seat_touch_notify_motion(comp.seat, time, id, x - nx + p->offset_x, y - ny + p->offset_y);
		}
		break;
	case P_POINTER:
		input_emulate_motion(time, x, y);
		break;
	default:
		break;
	}
}

static void
report_tap(uint32_t time, int32_t id)
{
	struct wlr_touch_point *tp = wlr_seat_touch_get_point(comp.seat, id);
	if (tp && tp->surface && t.seq_max == 1 && !t.seq_moved && time - t.seq_start <= TAP_MS) {
		textinput_tapped(tp->surface);
	}
}

static void
touch_up_at(uint32_t time, int32_t id, bool cancelled)
{
	struct point *p = point_get(id);
	if (!p) {
		return;
	}
	switch (p->mode) {
	case P_CLIENT:
		if (cancelled) {
			cancel_client(p);
		} else {
			report_tap(time, id);
			wlr_seat_touch_notify_up(comp.seat, time, id);
		}
		end_focus_press(p);
		break;
	case P_POINTER:
		if (cancelled) {
			input_emulate_cancel(time);
		} else {
			input_emulate_motion(time, p->x, p->y);
			input_emulate_button(time, BTN_LEFT, false);
		}
		break;
	case P_GESTURE:
		if (!t.spread_measured) {
			t.spread_measured = true;
			t.spread1 = spread(NULL, NULL);
		}
		t.sum_dx += p->x - p->gx;
		t.sum_dy += p->y - p->gy;
		t.lifted++;
		break;
	default:
		break;
	}
	point_free(p);
	if (points_down() > 0) {
		return;
	}
	if (t.gesture) {
		gesture_end();
		return;
	}
	/* klepnuti dvema prsty: prave tlacitko uprostred mezi nimi (jako Touchegg v 1.0.5) */
	if (!cancelled && t.seq_max == 2 && !t.seq_moved && time - t.seq_start <= TAP_MS && !comp.locked) {
		double x = t.tap_x / 2, y = t.tap_y / 2;
		input_emulate_motion(time, x, y);
		input_emulate_button(time, BTN_RIGHT, true);
		input_emulate_button(time, BTN_RIGHT, false);
		emit(LUXCOMP_EV_GESTURE, 0, LUXCOMP_GESTURE_TAP, 2, LUXCOMP_DIR_NONE);
	}
}

static void
touch_frame_all(void)
{
	wlr_seat_touch_notify_frame(comp.seat);
}

/* Okno tazene za vlastni zahlavi prstem (GTK, Firefox): prst na nem prevezme ukazatel (begin_grab) */
bool
touch_begin_grab(struct view *v)
{
	for (int i = 0; i < MAX_POINTS; i++) {
		struct point *p = &t.p[i];
		if (p->used && p->mode == P_CLIENT && p->view_id == v->id && t.pointer < 0) {
			end_focus_press(p);
			cancel_client(p);
			p->mode = P_POINTER;
			t.pointer = i;
			wlr_cursor_warp_closest(comp.cursor, NULL, p->x, p->y);
			return true;
		}
	}
	return false;
}

/* Prst drzi okno (dotyk zacal v nem a dostava ho aplikace): podminka pro presun a zmenu velikosti na zadost
 * aplikace. Serial dotyku se neporovnava, GTK posila serial posledniho prstu. */
bool
touch_press_on(struct view *v)
{
	for (int i = 0; i < MAX_POINTS; i++) {
		struct point *p = &t.p[i];
		if (p->used && p->mode == P_CLIENT && p->view_id == v->id) {
			return true;
		}
	}
	return false;
}

/* ---- zarizeni ---- */

static bool
builtin_name(const char *name)
{
	return name && (!strncmp(name, "eDP", 3) || !strncmp(name, "LVDS", 4) || !strncmp(name, "DSI", 3));
}

/* Vystup dotykove obrazovky: ten, ktery hlasi udev (output_name), jinak vestaveny displej, jinak NULL (cela plocha) */
struct wlr_output *
touch_builtin_output(const char *output_name)
{
	struct wlr_output *target = NULL;
	struct output *o;
	wl_list_for_each(o, &comp.outputs, link) {
		if (output_name && !strcmp(output_name, o->wlr_output->name)) {
			return o->wlr_output;
		}
		if (!target && builtin_name(o->wlr_output->name)) {
			target = o->wlr_output;
		}
	}
	return target;
}

static void
map_device(struct touch_dev *d)
{
	struct wlr_touch *touch = wlr_touch_from_input_device(d->dev);
	wlr_cursor_map_input_to_output(comp.cursor, d->dev, touch_builtin_output(touch->output_name));
}

void
touch_outputs_changed(void)
{
	struct touch_dev *d;
	wl_list_for_each(d, &t.devices, link) {
		map_device(d);
	}
	tablet_outputs_changed();
}

static void
device_destroy(struct wl_listener *listener, void *data)
{
	struct touch_dev *d = wl_container_of(listener, d, destroy);
	wl_list_remove(&d->destroy.link);
	wl_list_remove(&d->link);
	free(d);
	t.n_devices--;
	/* Odpojeny dotykovy displej: prsty, ktere na nem byly, nesmi zustat zaseknute. */
	if (t.n_devices <= 0) {
		touch_cancel_for_lock();
	}
	update_caps();
	tablet_outputs_changed();
	emit(LUXCOMP_EV_TOUCH_DEVICES, 0, t.n_devices, 0, 0);
}

void
touch_device_add(struct wlr_input_device *device)
{
	struct touch_dev *d = calloc(1, sizeof(*d));
	if (!d) {
		return;
	}
	d->dev = device;
	d->destroy.notify = device_destroy;
	wl_signal_add(&device->events.destroy, &d->destroy);
	wl_list_insert(&t.devices, &d->link);
	wlr_cursor_attach_input_device(comp.cursor, device);
	map_device(d);
	t.n_devices++;
	update_caps();
	tablet_outputs_changed();
	emit(LUXCOMP_EV_TOUCH_DEVICES, 0, t.n_devices, 0, 0);
}

int64_t
luxcomp_touch_devices(void)
{
	return t.n_devices;
}

/* ---- udalosti wlr_cursor ---- */

static void
on_down(struct wl_listener *listener, void *data)
{
	struct wlr_touch_down_event *e = data;
	double lx, ly;
	wlr_cursor_absolute_to_layout_coords(comp.cursor, &e->touch->base, e->x, e->y, &lx, &ly);
	touch_down_at(e->time_msec, e->touch_id, lx, ly);
}

static void
on_motion(struct wl_listener *listener, void *data)
{
	struct wlr_touch_motion_event *e = data;
	double lx, ly;
	wlr_cursor_absolute_to_layout_coords(comp.cursor, &e->touch->base, e->x, e->y, &lx, &ly);
	touch_motion_at(e->time_msec, e->touch_id, lx, ly);
}

static void
on_up(struct wl_listener *listener, void *data)
{
	struct wlr_touch_up_event *e = data;
	touch_up_at(e->time_msec, e->touch_id, false);
}

static void
on_cancel(struct wl_listener *listener, void *data)
{
	struct wlr_touch_cancel_event *e = data;
	touch_up_at(e->time_msec, e->touch_id, true);
}

static void
on_frame(struct wl_listener *listener, void *data)
{
	touch_frame_all();
}

/* touchpad: 3 a vic prstu jsou gesta LuxOS (aplikace dostavaji 1-2 prsty jako posouvani) */
static void
on_swipe_begin(struct wl_listener *listener, void *data)
{
	struct wlr_pointer_swipe_begin_event *e = data;
	t.pad_fingers = e->fingers;
	t.pad_dx = t.pad_dy = 0;
	t.pad_pinch = false;
}

static void
on_swipe_update(struct wl_listener *listener, void *data)
{
	struct wlr_pointer_swipe_update_event *e = data;
	t.pad_dx += e->dx;
	t.pad_dy += e->dy;
}

static void
on_swipe_end(struct wl_listener *listener, void *data)
{
	struct wlr_pointer_swipe_end_event *e = data;
	idle_activity();
	if (!e->cancelled && t.pad_fingers >= 3 && !comp.locked && hypot(t.pad_dx, t.pad_dy) >= PAD_SWIPE_MIN) {
		emit(LUXCOMP_EV_GESTURE, 0, LUXCOMP_GESTURE_SWIPE, t.pad_fingers, direction(t.pad_dx, t.pad_dy));
	}
	t.pad_fingers = 0;
}

static void
on_pinch_begin(struct wl_listener *listener, void *data)
{
	struct wlr_pointer_pinch_begin_event *e = data;
	t.pad_fingers = e->fingers;
	t.pad_scale = 1;
	t.pad_pinch = true;
}

static void
on_pinch_update(struct wl_listener *listener, void *data)
{
	struct wlr_pointer_pinch_update_event *e = data;
	t.pad_scale = e->scale;
}

static void
on_pinch_end(struct wl_listener *listener, void *data)
{
	struct wlr_pointer_pinch_end_event *e = data;
	idle_activity();
	if (!e->cancelled && t.pad_fingers >= 3 && !comp.locked) {
		if (t.pad_scale < 0.8) {
			emit(LUXCOMP_EV_GESTURE, 0, LUXCOMP_GESTURE_PINCH, t.pad_fingers, LUXCOMP_DIR_IN);
		} else if (t.pad_scale > 1.25) {
			emit(LUXCOMP_EV_GESTURE, 0, LUXCOMP_GESTURE_PINCH, t.pad_fingers, LUXCOMP_DIR_OUT);
		}
	}
	t.pad_fingers = 0;
	t.pad_pinch = false;
}

void
luxcomp_test_touch(int64_t action, int64_t id, int64_t x, int64_t y)
{
	if (!t.test_caps) {
		t.test_caps = true;
		update_caps();
	}
	uint32_t time = now_ms();
	switch (action) {
	case 0:
		touch_down_at(time, id, x, y);
		break;
	case 1:
		touch_motion_at(time, id, x, y);
		break;
	case 2:
		touch_up_at(time, id, false);
		break;
	case 3:
		touch_up_at(time, id, true);
		break;
	}
	touch_frame_all();
}

#define LISTEN(sig, fn) do { t.fn.notify = on_##fn; wl_signal_add(&comp.cursor->events.sig, &t.fn); } while (0)

void
touch_init(void)
{
	memset(&t, 0, sizeof(t));
	t.pointer = -1;
	wl_list_init(&t.devices);
	LISTEN(touch_down, down);
	LISTEN(touch_up, up);
	LISTEN(touch_motion, motion);
	LISTEN(touch_cancel, cancel);
	LISTEN(touch_frame, frame);
	LISTEN(swipe_begin, swipe_begin);
	LISTEN(swipe_update, swipe_update);
	LISTEN(swipe_end, swipe_end);
	LISTEN(pinch_begin, pinch_begin);
	LISTEN(pinch_update, pinch_update);
	LISTEN(pinch_end, pinch_end);
}

void
touch_finish(void)
{
	struct wl_listener *all[] = { &t.down, &t.up, &t.motion, &t.cancel, &t.frame, &t.swipe_begin,
		&t.swipe_update, &t.swipe_end, &t.pinch_begin, &t.pinch_update, &t.pinch_end };
	for (size_t i = 0; i < sizeof(all) / sizeof(all[0]); i++) {
		wl_list_remove(&all[i]->link);
	}
	for (int i = 0; i < MAX_POINTS; i++) {
		if (t.p[i].used) {
			point_free(&t.p[i]);
		}
	}
	struct touch_dev *d, *tmp;
	wl_list_for_each_safe(d, tmp, &t.devices, link) {
		wl_list_remove(&d->destroy.link);
		wl_list_remove(&d->link);
		free(d);
	}
}
