/* Pero (stylus) na dotykove obrazovce a grafickem tabletu (Surface, ROG Flow, Wacom).
 *
 * Aplikace s tablet-v2 (GTK 3/4, Qt, Krita, GIMP, Xournal++, Firefox pres GTK) dostane pero jako pero: tlak, naklon,
 * tlacitka pera, guma. Jinde (zahlavi a tlacitka oken, plocha, XWayland, aplikace bez tabletu) pero funguje jako
 * mys: hrot = leve tlacitko, tlacitko pera = prave, druhe tlacitko = prostredni; vznaseni nad obrazovkou hybe
 * ukazatelem. Okno s vlastnim zahlavim tazene perem (xdg_toplevel.move) jede za perem.
 * Pero u obrazovky vypne dotyk (dlan polozena pri psani neklika, jako ve Windows).
 * Tablet patri vestavenemu displeji, pokud ma pocitac dotykovou obrazovku (notebook 2v1, tablet: pero kresli na
 * displej a otaci se s nim); samostatny graficky tablet bez dotykove obrazovky pokryva celou plochu. */
#define _GNU_SOURCE
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <wlr/interfaces/wlr_tablet_tool.h>
#include <wlr/types/wlr_compositor.h>
#include <wlr/types/wlr_cursor.h>
#include <wlr/types/wlr_input_device.h>
#include <wlr/types/wlr_output_layout.h>
#include <wlr/types/wlr_scene.h>
#include <wlr/types/wlr_seat.h>
#include <wlr/types/wlr_tablet_tool.h>
#include <wlr/types/wlr_tablet_v2.h>
#include <linux/input-event-codes.h>
#include "internal.h"

#define TAP_MOVE 16.0	/* px, a longer stroke is not a tap */

enum tool_mode {
	T_NONE,			/* mimo obrazovku */
	T_CLIENT,		/* tablet-v2 aplikaci */
	T_POINTER,		/* jako mys */
};

struct tablet_dev {
	struct wl_list link;
	struct wlr_input_device *dev;
	struct wlr_tablet_v2_tablet *v2;
	struct wl_listener destroy;
};

struct tool {
	struct wl_list link;
	struct wlr_tablet_tool *wlr;
	struct wlr_tablet_v2_tablet_tool *v2;
	struct tablet_dev *tablet;	/* tablet, ze ktereho prisla posledni udalost */
	enum tool_mode mode;
	double x, y;			/* poloha v rozlozeni */
	bool down;			/* hrot na obrazovce */
	double down_x, down_y;		/* where the tip touched the screen */
	int buttons;			/* drzena tlacitka pera */
	/* aplikace: drzeny povrch (hrot nebo tlacitko dole), souradnice vuci jeho soucasne poloze jako held v input.c */
	struct wlr_scene_buffer *buffer;
	double offset_x, offset_y;
	struct wl_listener buffer_destroy;
	int64_t view_id;
	int part;
	bool focus_press;		/* politika dostala stisk (fokus, zvednuti okna) */
	uint32_t pointer_buttons[4];	/* emulovana tlacitka mysi drzena perem */
	int n_pointer_buttons;
	struct wl_listener destroy, set_cursor;
};

static struct {
	struct wlr_tablet_manager_v2 *manager;
	struct wl_list devices;
	struct wl_list tools;
	int near;			/* nastroju u obrazovky */
	struct wl_listener axis, proximity, tip, button;
	/* luxcomp_test_tablet: tablet bez zarizeni */
	bool test_ready;
	struct wlr_tablet test_tablet;
	struct wlr_tablet_tool test_tool;
} tb;

static uint32_t
now_ms(void)
{
	struct timespec ts;
	clock_gettime(CLOCK_MONOTONIC, &ts);
	return (uint32_t)(ts.tv_sec * 1000 + ts.tv_nsec / 1000000);
}

bool
tablet_pen_near(void)
{
	return tb.near > 0;
}

/* ---- drzeny povrch ---- */

static void
buffer_destroyed(struct wl_listener *listener, void *data)
{
	struct tool *t = wl_container_of(listener, t, buffer_destroy);
	wl_list_remove(&t->buffer_destroy.link);
	t->buffer = NULL;
}

static void
set_buffer(struct tool *t, struct wlr_scene_buffer *buffer)
{
	if (t->buffer) {
		wl_list_remove(&t->buffer_destroy.link);
		t->buffer = NULL;
	}
	if (buffer) {
		t->buffer = buffer;
		t->buffer_destroy.notify = buffer_destroyed;
		wl_signal_add(&buffer->node.events.destroy, &t->buffer_destroy);
	}
}

static bool
holding(struct tool *t)
{
	return t->down || t->buttons > 0;
}

static void
end_focus_press(struct tool *t)
{
	if (t->focus_press) {
		t->focus_press = false;
		emit(LUXCOMP_EV_BUTTON, t->view_id, BTN_LEFT, 0, t->part);
	}
}

/* ---- jako mys ---- */

static void
pointer_press(struct tool *t, uint32_t time, uint32_t button)
{
	if (t->n_pointer_buttons >= 4) {
		return;
	}
	t->pointer_buttons[t->n_pointer_buttons++] = button;
	input_emulate_button(time, button, true);
}

static void
pointer_release(struct tool *t, uint32_t time, uint32_t button)
{
	for (int i = 0; i < t->n_pointer_buttons; i++) {
		if (t->pointer_buttons[i] == button) {
			t->pointer_buttons[i] = t->pointer_buttons[--t->n_pointer_buttons];
			input_emulate_button(time, button, false);
			return;
		}
	}
}

static void
pointer_release_all(struct tool *t, uint32_t time)
{
	while (t->n_pointer_buttons > 0) {
		pointer_release(t, time, t->pointer_buttons[t->n_pointer_buttons - 1]);
	}
}

/* tlacitko pera jako tlacitko mysi */
static uint32_t
mouse_button(uint32_t button)
{
	switch (button) {
	case BTN_STYLUS:
		return BTN_RIGHT;
	default:
		return BTN_MIDDLE;
	}
}

/* ---- poloha ---- */

static void
client_motion(struct tool *t)
{
	int nx, ny;
	wlr_scene_node_coords(&t->buffer->node, &nx, &ny);
	wlr_send_tablet_v2_tablet_tool_motion(t->v2, t->x - nx + t->offset_x, t->y - ny + t->offset_y);
}

static void
leave_client(struct tool *t)
{
	if (t->v2->focused_surface) {
		wlr_send_tablet_v2_tablet_tool_proximity_out(t->v2);
	}
	set_buffer(t, NULL);
}

/* Pero se pohnulo: drzeny povrch dostane pohyb, jinak se podle toho, co je pod perem, vybere aplikace nebo mys */
static void
tool_moved(struct tool *t, uint32_t time)
{
	if (t->mode == T_CLIENT && holding(t)) {
		wlr_cursor_warp_closest(comp.cursor, NULL, t->x, t->y);
		if (t->buffer) {
			client_motion(t);
		}
		return;
	}
	if (t->mode == T_POINTER && t->n_pointer_buttons > 0) {
		input_emulate_motion(time, t->x, t->y);
		return;
	}
	struct view *v;
	struct layer *l;
	struct wlr_surface *surface;
	struct wlr_scene_buffer *buffer;
	double sx, sy;
	int part = input_hit_test(t->x, t->y, &v, &l, &surface, &sx, &sy, &buffer);
	if (surface && buffer && t->tablet && (part == LUXCOMP_PART_CLIENT || part == LUXCOMP_PART_LAYER)
			&& comp.grab == GRAB_NONE && wlr_surface_accepts_tablet_v2(surface, t->tablet->v2)) {
		bool entered = t->mode != T_CLIENT || t->v2->focused_surface != surface;
		t->mode = T_CLIENT;
		wlr_cursor_warp_closest(comp.cursor, NULL, t->x, t->y);
		if (entered) {
			/* ukazatel z aplikace odejde, at nedostava pero dvakrat; obrazek kurzoru si nastavi pres tablet */
			if (!wlr_seat_pointer_has_grab(comp.seat) && comp.seat->pointer_state.button_count == 0) {
				wlr_seat_pointer_clear_focus(comp.seat);
			}
			cursor_default();
			wlr_send_tablet_v2_tablet_tool_proximity_in(t->v2, t->tablet->v2, surface);
		}
		int nx, ny;
		wlr_scene_node_coords(&buffer->node, &nx, &ny);
		t->offset_x = sx - (t->x - nx);
		t->offset_y = sy - (t->y - ny);
		set_buffer(t, buffer);
		t->view_id = v ? v->id : 0;
		t->part = part;
		client_motion(t);
		return;
	}
	if (t->mode == T_CLIENT) {
		leave_client(t);
	}
	t->mode = T_POINTER;
	input_emulate_motion(time, t->x, t->y);
}

/* ---- nastroje ---- */

static void
tool_destroy(struct wl_listener *listener, void *data)
{
	struct tool *t = wl_container_of(listener, t, destroy);
	if (t->mode != T_NONE) {
		tb.near--;
	}
	pointer_release_all(t, now_ms());
	end_focus_press(t);
	set_buffer(t, NULL);
	wl_list_remove(&t->destroy.link);
	wl_list_remove(&t->set_cursor.link);
	wl_list_remove(&t->link);
	t->wlr->data = NULL;
	free(t);
}

/* obrazek kurzoru od aplikace, ktera ma pero */
static void
tool_set_cursor(struct wl_listener *listener, void *data)
{
	struct tool *t = wl_container_of(listener, t, set_cursor);
	struct wlr_tablet_v2_event_cursor *e = data;
	if (t->mode != T_CLIENT || !t->v2->focused_surface || comp.cursor_hidden || !e->seat_client) {
		return;
	}
	if (e->seat_client->client != wl_resource_get_client(t->v2->focused_surface->resource)) {
		return;
	}
	wlr_cursor_set_surface(comp.cursor, e->surface, e->hotspot_x, e->hotspot_y);
}

static struct tool *
tool_get(struct wlr_tablet_tool *wlr, struct wlr_tablet *tablet)
{
	struct tool *t = wlr->data;
	if (!t) {
		t = calloc(1, sizeof(*t));
		if (!t) {
			return NULL;
		}
		t->wlr = wlr;
		t->v2 = wlr_tablet_tool_create(tb.manager, comp.seat, wlr);
		if (!t->v2) {
			free(t);
			return NULL;
		}
		t->destroy.notify = tool_destroy;
		wl_signal_add(&wlr->events.destroy, &t->destroy);
		t->set_cursor.notify = tool_set_cursor;
		wl_signal_add(&t->v2->events.set_cursor, &t->set_cursor);
		wl_list_insert(&tb.tools, &t->link);
		wlr->data = t;
	}
	struct tablet_dev *d = tablet->data;
	if (!d) {
		return NULL;
	}
	if (t->tablet != d && t->mode == T_CLIENT && !holding(t)) {
		leave_client(t);
		t->mode = T_POINTER;
	}
	t->tablet = d;
	return t;
}

static void
to_layout(struct wlr_tablet *tablet, double x, double y, double *lx, double *ly)
{
	wlr_cursor_absolute_to_layout_coords(comp.cursor, &tablet->base, x, y, lx, ly);
}

static void
on_proximity(struct wl_listener *listener, void *data)
{
	struct wlr_tablet_tool_proximity_event *e = data;
	struct tool *t = tool_get(e->tool, e->tablet);
	if (!t) {
		return;
	}
	idle_activity();
	if (e->state == WLR_TABLET_TOOL_PROXIMITY_IN) {
		if (t->mode == T_NONE) {
			tb.near++;
			t->mode = T_POINTER;
		}
		cursor_show(LUXCOMP_INPUT_KIND_PEN);
		to_layout(e->tablet, e->x, e->y, &t->x, &t->y);
		tool_moved(t, e->time_msec);
		return;
	}
	/* pero odeslo: hrot a tlacitka uz libinput pustil, jinak je pustit ted */
	if (t->down && t->mode == T_CLIENT) {
		wlr_send_tablet_v2_tablet_tool_up(t->v2);
	}
	t->down = false;
	t->buttons = 0;
	end_focus_press(t);
	pointer_release_all(t, e->time_msec);
	leave_client(t);
	if (t->mode != T_NONE) {
		tb.near--;
	}
	t->mode = T_NONE;
}

void
tablet_cancel_for_lock(void)
{
	struct tool *t;
	wl_list_for_each(t, &tb.tools, link) {
		if (t->mode == T_CLIENT && t->down) {
			wlr_send_tablet_v2_tablet_tool_up(t->v2);
		}
		end_focus_press(t);
		pointer_release_all(t, now_ms());
		leave_client(t);
		t->down = false;
		t->buttons = 0;
		t->mode = T_NONE;
	}
	tb.near = 0;
}

static void
on_axis(struct wl_listener *listener, void *data)
{
	struct wlr_tablet_tool_axis_event *e = data;
	struct tool *t = tool_get(e->tool, e->tablet);
	if (!t || t->mode == T_NONE) {
		return;
	}
	idle_activity();
	if (e->updated_axes & (WLR_TABLET_TOOL_AXIS_X | WLR_TABLET_TOOL_AXIS_Y)) {
		/* osa, ktera se nezmenila, zustava (wlr_cursor ji pri otocenem displeji prepocita) */
		double lx, ly;
		to_layout(e->tablet, e->updated_axes & WLR_TABLET_TOOL_AXIS_X ? e->x : NAN,
			e->updated_axes & WLR_TABLET_TOOL_AXIS_Y ? e->y : NAN, &lx, &ly);
		if (e->updated_axes & WLR_TABLET_TOOL_AXIS_X) {
			t->x = lx;
		}
		if (e->updated_axes & WLR_TABLET_TOOL_AXIS_Y) {
			t->y = ly;
		}
		tool_moved(t, e->time_msec);
	}
	if (t->mode != T_CLIENT || !t->v2->focused_surface) {
		return;
	}
	if (e->updated_axes & WLR_TABLET_TOOL_AXIS_PRESSURE) {
		wlr_send_tablet_v2_tablet_tool_pressure(t->v2, e->pressure);
	}
	if (e->updated_axes & WLR_TABLET_TOOL_AXIS_DISTANCE) {
		wlr_send_tablet_v2_tablet_tool_distance(t->v2, e->distance);
	}
	if (e->updated_axes & (WLR_TABLET_TOOL_AXIS_TILT_X | WLR_TABLET_TOOL_AXIS_TILT_Y)) {
		wlr_send_tablet_v2_tablet_tool_tilt(t->v2, e->tilt_x, e->tilt_y);
	}
	if (e->updated_axes & WLR_TABLET_TOOL_AXIS_ROTATION) {
		wlr_send_tablet_v2_tablet_tool_rotation(t->v2, e->rotation);
	}
	if (e->updated_axes & WLR_TABLET_TOOL_AXIS_SLIDER) {
		wlr_send_tablet_v2_tablet_tool_slider(t->v2, e->slider);
	}
	if (e->updated_axes & WLR_TABLET_TOOL_AXIS_WHEEL) {
		wlr_send_tablet_v2_tablet_tool_wheel(t->v2, e->wheel_delta, 0);
	}
}

/* Stisk do aplikace: fokus a zvednuti okna jako po kliknuti (politika dostane stisk) */
static void
client_press(struct tool *t)
{
	if (t->focus_press) {
		return;
	}
	struct view *v = t->view_id ? view_by_id(t->view_id) : NULL;
	struct layer *l = NULL;
	if (t->part == LUXCOMP_PART_LAYER) {
		struct view *hv;
		struct wlr_surface *s;
		struct wlr_scene_buffer *b;
		double sx, sy;
		input_hit_test(t->x, t->y, &hv, &l, &s, &sx, &sy, &b);
	}
	input_press_focus(v, l);
	t->focus_press = true;
	emit(LUXCOMP_EV_BUTTON, t->view_id, BTN_LEFT, 1, t->part);
}

static void
client_release(struct tool *t, uint32_t time)
{
	if (holding(t)) {
		return;
	}
	end_focus_press(t);
	/* pero pustene mimo drzeny povrch: znovu podle toho, co je pod nim */
	tool_moved(t, time);
}

static void
on_tip(struct wl_listener *listener, void *data)
{
	struct wlr_tablet_tool_tip_event *e = data;
	struct tool *t = tool_get(e->tool, e->tablet);
	if (!t) {
		return;
	}
	idle_activity();
	bool down = e->state == WLR_TABLET_TOOL_TIP_DOWN;
	if (t->mode == T_NONE) {
		/* hrot bez priblizeni (nektere ovladace): priblizeni ted */
		tb.near++;
		t->mode = T_POINTER;
	}
	if (down) {
		input_pressed();
		cursor_show(LUXCOMP_INPUT_KIND_PEN);
		to_layout(e->tablet, e->x, e->y, &t->x, &t->y);
		tool_moved(t, e->time_msec);
	}
	if (down == t->down) {
		return;
	}
	t->down = down;
	if (t->mode == T_CLIENT) {
		if (down) {
			t->down_x = t->x;
			t->down_y = t->y;
			client_press(t);
			wlr_send_tablet_v2_tablet_tool_down(t->v2);
		} else {
			if (t->v2->focused_surface && hypot(t->x - t->down_x, t->y - t->down_y) < TAP_MOVE) {
				textinput_tapped(t->v2->focused_surface);
			}
			wlr_send_tablet_v2_tablet_tool_up(t->v2);
			client_release(t, e->time_msec);
		}
		return;
	}
	if (down) {
		pointer_press(t, e->time_msec, BTN_LEFT);
	} else {
		pointer_release(t, e->time_msec, BTN_LEFT);
	}
}

static void
on_button(struct wl_listener *listener, void *data)
{
	struct wlr_tablet_tool_button_event *e = data;
	struct tool *t = tool_get(e->tool, e->tablet);
	if (!t || t->mode == T_NONE) {
		return;
	}
	idle_activity();
	bool pressed = e->state == WLR_BUTTON_PRESSED;
	if (pressed) {
		input_pressed();
	}
	if (t->mode == T_CLIENT) {
		t->buttons += pressed ? 1 : (t->buttons > 0 ? -1 : 0);
		if (pressed) {
			client_press(t);
		}
		wlr_send_tablet_v2_tablet_tool_button(t->v2, e->button,
			pressed ? ZWP_TABLET_PAD_V2_BUTTON_STATE_PRESSED : ZWP_TABLET_PAD_V2_BUTTON_STATE_RELEASED);
		if (!pressed) {
			client_release(t, e->time_msec);
		}
		return;
	}
	if (pressed) {
		pointer_press(t, e->time_msec, mouse_button(e->button));
	} else {
		pointer_release(t, e->time_msec, mouse_button(e->button));
	}
}

/* Okno tazene za vlastni zahlavi perem (GTK, Firefox): pero na nem prevezme ukazatel (begin_grab) */
bool
tablet_begin_grab(struct view *v)
{
	struct tool *t;
	wl_list_for_each(t, &tb.tools, link) {
		if (t->mode == T_CLIENT && t->down && t->view_id == v->id) {
			end_focus_press(t);
			wlr_send_tablet_v2_tablet_tool_up(t->v2);
			leave_client(t);
			t->buttons = 0;
			t->mode = T_POINTER;
			wlr_cursor_warp_closest(comp.cursor, NULL, t->x, t->y);
			/* zvednuti hrotu pusti leve tlacitko a tim tazeni skonci */
			t->pointer_buttons[0] = BTN_LEFT;
			t->n_pointer_buttons = 1;
			return true;
		}
	}
	return false;
}

/* ---- zarizeni ---- */

static void
map_device(struct tablet_dev *d)
{
	struct wlr_output *target = luxcomp_touch_devices() > 0 ? touch_builtin_output(NULL) : NULL;
	wlr_cursor_map_input_to_output(comp.cursor, d->dev, target);
}

/* Hrot nebo tlacitko pera drzi okno; serial musi patrit tomu stisku (check_serial, aplikace s tablet-v2),
 * u pera emulovaneho jako mys staci drzeni (serial pak hlida ukazatel v input.c) */
bool
tablet_press_on(struct view *v, uint32_t serial, bool check_serial)
{
	struct tool *t;
	wl_list_for_each(t, &tb.tools, link) {
		if (t->mode != T_CLIENT || t->view_id != v->id || (!t->down && !t->buttons)) {
			continue;
		}
		if (!check_serial || !t->v2) {
			return true;
		}
		if (t->v2->is_down && t->v2->down_serial == serial) {
			return true;
		}
		for (size_t i = 0; i < t->v2->num_buttons; i++) {
			if (t->v2->pressed_serials[i] == serial) {
				return true;
			}
		}
	}
	return false;
}

void
tablet_outputs_changed(void)
{
	struct tablet_dev *d;
	wl_list_for_each(d, &tb.devices, link) {
		map_device(d);
	}
}

static void
device_destroy(struct wl_listener *listener, void *data)
{
	struct tablet_dev *d = wl_container_of(listener, d, destroy);
	wlr_tablet_from_input_device(d->dev)->data = NULL;
	struct tool *t;
	wl_list_for_each(t, &tb.tools, link) {
		if (t->tablet == d) {
			t->tablet = NULL;
		}
	}
	wl_list_remove(&d->destroy.link);
	wl_list_remove(&d->link);
	free(d);
}

void
tablet_device_add(struct wlr_input_device *device)
{
	struct tablet_dev *d = calloc(1, sizeof(*d));
	if (!d) {
		return;
	}
	d->dev = device;
	d->v2 = wlr_tablet_create(tb.manager, comp.seat, device);
	if (!d->v2) {
		free(d);
		return;
	}
	wlr_tablet_from_input_device(device)->data = d;
	d->destroy.notify = device_destroy;
	wl_signal_add(&device->events.destroy, &d->destroy);
	wl_list_insert(&tb.devices, &d->link);
	wlr_cursor_attach_input_device(comp.cursor, device);
	map_device(d);
}

/* ---- testy ---- */

static const struct wlr_tablet_impl test_impl = { .name = "luxcomp-test-tablet" };

void
luxcomp_test_tablet(int64_t action, int64_t a, int64_t b, int64_t c)
{
	if (!tb.test_ready) {
		tb.test_ready = true;
		wlr_tablet_init(&tb.test_tablet, &test_impl, "luxcomp test pen");
		memset(&tb.test_tool, 0, sizeof(tb.test_tool));
		tb.test_tool.type = WLR_TABLET_TOOL_TYPE_PEN;
		tb.test_tool.pressure = tb.test_tool.tilt = true;
		wl_signal_init(&tb.test_tool.events.destroy);
		tablet_device_add(&tb.test_tablet.base);
	}
	struct wlr_box box;
	wlr_output_layout_get_box(comp.layout, NULL, &box);
	double nx = box.width > 0 ? (double)(a - box.x) / box.width : 0;
	double ny = box.height > 0 ? (double)(b - box.y) / box.height : 0;
	struct wlr_tablet *tablet = &tb.test_tablet;
	struct wlr_tablet_tool *tool = &tb.test_tool;
	uint32_t time = now_ms();
	switch (action) {
	case 0:
	case 4: {
		struct wlr_tablet_tool_proximity_event e = { .tablet = tablet, .tool = tool, .time_msec = time,
			.x = nx, .y = ny,
			.state = action == 0 ? WLR_TABLET_TOOL_PROXIMITY_IN : WLR_TABLET_TOOL_PROXIMITY_OUT };
		wl_signal_emit_mutable(&tablet->events.proximity, &e);
		break;
	}
	case 1: {
		struct wlr_tablet_tool_axis_event e = { .tablet = tablet, .tool = tool, .time_msec = time,
			.updated_axes = WLR_TABLET_TOOL_AXIS_X | WLR_TABLET_TOOL_AXIS_Y, .x = nx, .y = ny };
		if (c > 0) {
			e.updated_axes |= WLR_TABLET_TOOL_AXIS_PRESSURE;
			e.pressure = c / 1000.0;
		}
		wl_signal_emit_mutable(&tablet->events.axis, &e);
		break;
	}
	case 2:
	case 3: {
		struct tool *t = tool->data;
		struct wlr_tablet_tool_tip_event e = { .tablet = tablet, .tool = tool, .time_msec = time,
			.x = t ? 0 : nx, .y = t ? 0 : ny,
			.state = action == 2 ? WLR_TABLET_TOOL_TIP_DOWN : WLR_TABLET_TOOL_TIP_UP };
		if (t) {
			/* hrot tam, kde pero je (libinput posila polohu hrotu) */
			struct wlr_box ob = box;
			e.x = ob.width > 0 ? (t->x - ob.x) / ob.width : 0;
			e.y = ob.height > 0 ? (t->y - ob.y) / ob.height : 0;
		}
		wl_signal_emit_mutable(&tablet->events.tip, &e);
		break;
	}
	case 5:
	case 6: {
		struct wlr_tablet_tool_button_event e = { .tablet = tablet, .tool = tool, .time_msec = time,
			.button = a, .state = action == 5 ? WLR_BUTTON_PRESSED : WLR_BUTTON_RELEASED };
		wl_signal_emit_mutable(&tablet->events.button, &e);
		break;
	}
	}
}

#define LISTEN(sig, fn) do { tb.fn.notify = on_##fn; wl_signal_add(&comp.cursor->events.sig, &tb.fn); } while (0)

void
tablet_init(void)
{
	memset(&tb, 0, sizeof(tb));
	wl_list_init(&tb.devices);
	wl_list_init(&tb.tools);
	tb.manager = wlr_tablet_v2_create(comp.display);
	LISTEN(tablet_tool_axis, axis);
	LISTEN(tablet_tool_proximity, proximity);
	LISTEN(tablet_tool_tip, tip);
	LISTEN(tablet_tool_button, button);
}

void
tablet_finish(void)
{
	wl_list_remove(&tb.axis.link);
	wl_list_remove(&tb.proximity.link);
	wl_list_remove(&tb.tip.link);
	wl_list_remove(&tb.button.link);
	struct tablet_dev *d, *tmp;
	wl_list_for_each_safe(d, tmp, &tb.devices, link) {
		wl_list_remove(&d->destroy.link);
		wl_list_remove(&d->link);
		free(d);
	}
}
