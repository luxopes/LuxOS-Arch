/*
 * ext-session-lock-v1. Zamek kryje vsechno nepruhlednou plochou v barve LuxOS hned pri
 * zamceni; zamykaci plochy (jedna na vystup) jsou nad ni. Klavesnici a ukazatel dostavaji jen
 * ony (seat_focus_surface, hit_test v input.c). Kdyz zamykac skonci bez odemceni, obrazovka
 * zustane zakryta a zamknuta, dokud ji neodemkne novy zamykac.
 */
#include <stdlib.h>
#include <wlr/types/wlr_output.h>
#include <wlr/types/wlr_output_layout.h>
#include <wlr/types/wlr_scene.h>
#include <wlr/types/wlr_seat.h>
#include <wlr/types/wlr_session_lock_v1.h>
#include "internal.h"

struct lock_surface {
	struct wlr_session_lock_surface_v1 *surface;
	struct wlr_scene_tree *tree;
	struct wlr_box box;		/* posledni poloha a velikost poslana v configure */
	struct wl_listener map, destroy;
};

static struct wl_listener layout_change;

/* Plocha zamku presne na svem vystupu; configure jen pri zmene velikosti (rezim, meritko, otoceni) */
static void
place_lock_surface(struct lock_surface *ls)
{
	struct wlr_box box;
	wlr_output_layout_get_box(comp.layout, ls->surface->output, &box);
	if (wlr_box_empty(&box)) {
		return;
	}
	if (ls->tree) {
		wlr_scene_node_set_position(&ls->tree->node, box.x, box.y);
	}
	if (box.width != ls->box.width || box.height != ls->box.height) {
		wlr_session_lock_surface_v1_configure(ls->surface, box.width, box.height);
	}
	ls->box = box;
}

/* Zmena rezimu, meritka nebo polohy vystupu behem zamku: zamykaci plochy dostanou novou velikost */
static void
lock_layout_change(struct wl_listener *listener, void *data)
{
	if (!comp.lock) {
		return;
	}
	struct wlr_session_lock_surface_v1 *s;
	wl_list_for_each(s, &comp.lock->surfaces, link) {
		if (s->data) {
			place_lock_surface(s->data);
		}
	}
}

static void
set_cover_color(void)
{
	uint32_t c = comp.lock_color;
	float color[4] = { (c >> 16 & 0xff) / 255.0f, (c >> 8 & 0xff) / 255.0f,
		(c & 0xff) / 255.0f, 1.0f };
	wlr_scene_rect_set_color(comp.lock_cover, color);
}

static void
focus_lock_surface(struct wlr_surface *surface)
{
	seat_focus_surface(surface);
	cursor_rebase();
}

static void
lock_surface_map(struct wl_listener *listener, void *data)
{
	struct lock_surface *ls = wl_container_of(listener, ls, map);
	struct wlr_surface *focused = comp.seat->keyboard_state.focused_surface;
	if (!focused || !wlr_session_lock_surface_v1_try_from_wlr_surface(focused)) {
		focus_lock_surface(ls->surface->surface);
	}
}

static void
lock_surface_destroy(struct wl_listener *listener, void *data)
{
	struct lock_surface *ls = wl_container_of(listener, ls, destroy);
	wl_list_remove(&ls->map.link);
	wl_list_remove(&ls->destroy.link);
	if (ls->tree) {
		wlr_scene_node_destroy(&ls->tree->node);
	}
	if (comp.seat->keyboard_state.focused_surface == ls->surface->surface) {
		wlr_seat_keyboard_notify_clear_focus(comp.seat);
		/* klavesnice na jinou zamykaci plochu, je-li */
		struct wlr_session_lock_surface_v1 *other;
		if (comp.lock) {
			wl_list_for_each(other, &comp.lock->surfaces, link) {
				if (other != ls->surface && other->surface->mapped) {
					focus_lock_surface(other->surface);
					break;
				}
			}
		}
	}
	ls->surface->data = NULL;
	free(ls);
}

static void
new_lock_surface(struct wl_listener *listener, void *data)
{
	struct wlr_session_lock_surface_v1 *s = data;
	struct lock_surface *ls = calloc(1, sizeof(*ls));
	if (!ls) {
		return;
	}
	ls->surface = s;
	s->data = ls;
	ls->tree = wlr_scene_subsurface_tree_create(comp.lock_tree, s->surface);
	tree_track(&ls->tree);
	place_lock_surface(ls);
	ls->map.notify = lock_surface_map;
	wl_signal_add(&s->surface->events.map, &ls->map);
	ls->destroy.notify = lock_surface_destroy;
	wl_signal_add(&s->events.destroy, &ls->destroy);
}

static void
detach(void)
{
	wl_list_remove(&comp.lock_surface.link);
	wl_list_remove(&comp.lock_unlock.link);
	wl_list_remove(&comp.lock_destroy.link);
	comp.lock = NULL;
}

static void
lock_unlock(struct wl_listener *listener, void *data)
{
	detach();
	comp.locked = false;
	wlr_scene_node_set_enabled(&comp.desktop_tree->node, true);
	wlr_scene_node_set_enabled(&comp.lock_cover->node, false);
	wlr_scene_node_set_enabled(&comp.lock_tree->node, false);
	if (comp.layer_focus) {
		seat_focus_surface(comp.layer_focus);
	} else {
		luxcomp_view_focus(comp.focused ? comp.focused->id : 0);
	}
	cursor_rebase();
	emit(LUXCOMP_EV_LOCK, 0, 0, 0, 0);
}

/* Zamykac skoncil (pad, kill) bez unlock: zustava zamceno */
static void
lock_destroy(struct wl_listener *listener, void *data)
{
	detach();
	emit(LUXCOMP_EV_LOCK, 0, 1, 1, 0);
}

static void
new_lock(struct wl_listener *listener, void *data)
{
	struct wlr_session_lock_v1 *lock = data;
	if (comp.lock) {
		/* zamyka uz jiny zivy zamykac */
		wlr_session_lock_v1_destroy(lock);
		return;
	}
	comp.lock = lock;
	comp.lock_surface.notify = new_lock_surface;
	wl_signal_add(&lock->events.new_surface, &comp.lock_surface);
	comp.lock_unlock.notify = lock_unlock;
	wl_signal_add(&lock->events.unlock, &comp.lock_unlock);
	comp.lock_destroy.notify = lock_destroy;
	wl_signal_add(&lock->events.destroy, &comp.lock_destroy);
	comp.lock_sent = false;
	luxcomp_lock_begin();
	lock_check_presented();
}

void
luxcomp_lock_begin(void)
{
	if (comp.locked) {
		return;
	}
	comp.locked = true;
	comp.grab = GRAB_NONE;
	comp.grab_view = NULL;
	set_cover_color();
	wlr_scene_node_set_enabled(&comp.desktop_tree->node, false);
	foreign_stop_captures();
	wlr_scene_node_set_enabled(&comp.lock_tree->node, true);
	wlr_scene_node_set_enabled(&comp.lock_cover->node, true);
	/* Otevrena nabidka (xdg_popup s grabem) si jinak klavesnici nechala: pri grabu wlroots zmenu zamereni
	 * zahodi a klavesy sly nabidce pod zamkem - na zamcene obrazovce sla mys, heslo ne (2026-11-29).
	 * Ukoncenim grabu se nabidka zavre (popup_done). */
	wlr_seat_keyboard_end_grab(comp.seat);
	wlr_seat_pointer_end_grab(comp.seat);
	wlr_seat_touch_end_grab(comp.seat);
	wlr_seat_keyboard_notify_clear_focus(comp.seat);
	cursor_rebase();
	touch_cancel_for_lock();
	tablet_cancel_for_lock();
	input_emulate_cancel(0);
	struct output *o;
	wl_list_for_each(o, &comp.outputs, link) {
		o->lock_pending = false;
		o->lock_shown = false;
		wlr_output_schedule_frame(o->wlr_output);
	}
	emit(LUXCOMP_EV_LOCK, 0, 1, 0, 0);
}

void
lock_check_presented(void)
{
	if (!comp.lock || comp.lock_sent) {
		return;
	}
	struct output *o;
	wl_list_for_each(o, &comp.outputs, link) {
		if (!o->lock_shown && o->wlr_output->enabled) {
			return;
		}
	}
	comp.lock_sent = true;
	wlr_session_lock_v1_send_locked(comp.lock);
}

bool
lock_commit_frame(struct output *o, const struct wlr_output_state *state)
{
	struct wlr_output *output = o->wlr_output;
	bool track = comp.locked && !o->lock_shown && !o->lock_pending
		&& (state->committed & WLR_OUTPUT_STATE_BUFFER);
	if (track) {
		o->lock_seq = output->commit_seq + 1;
		o->lock_pending = true;
	}
	bool ok = wlr_output_commit_state(output, state);
	if (track && !ok) {
		o->lock_pending = false;
	}
	return ok;
}

void
lock_output_presented(struct output *o, const struct wlr_output_event_present *event)
{
	if (!comp.locked || !o->lock_pending || event->commit_seq != o->lock_seq) {
		return;
	}
	o->lock_pending = false;
	if (event->presented) {
		o->lock_shown = true;
		lock_check_presented();
	} else {
		wlr_damage_ring_add_whole(&o->scene_output->damage_ring);
		wlr_output_schedule_frame(o->wlr_output);
	}
}

void
lock_init(void)
{
	struct wlr_session_lock_manager_v1 *mgr = wlr_session_lock_manager_v1_create(comp.display);
	comp.new_lock.notify = new_lock;
	wl_signal_add(&mgr->events.new_lock, &comp.new_lock);
	security_mark(mgr->global, LUXCOMP_LOCK);
	comp.lock_tree = wlr_scene_tree_create(&comp.scene->tree);
	/* klavesnice na obrazovce nad zamkem: na tabletu bez klavesnice se jinak heslo nenapise (core.c layer_osk) */
	comp.layer_osk = wlr_scene_tree_create(&comp.scene->tree);
	comp.lock_color = 0x1c1c1e;
	float color[4] = { 0, 0, 0, 1 };
	/* Pozor: vetsi obdelnik (napr. 1048576) se ve wlr_scene nevykresli a plocha by zustala videt */
	comp.lock_cover = wlr_scene_rect_create(comp.lock_tree, 32768, 32768, color);
	wlr_scene_node_set_position(&comp.lock_cover->node, -16384, -16384);
	wlr_scene_node_set_enabled(&comp.lock_tree->node, false);
	layout_change.notify = lock_layout_change;
	wl_signal_add(&comp.layout->events.change, &layout_change);
}

void
lock_finish(void)
{
	wl_list_remove(&layout_change.link);
}

int64_t
luxcomp_locked(void)
{
	return comp.locked;
}
