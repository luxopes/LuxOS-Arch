/* text-input-v3: kompozitor vi, kdy ma zamerena aplikace aktivni textove pole (GTK 3/4, Qt, Firefox, Chromium).
 * Politika podle toho ukazuje klavesnici na obrazovce (LUXCOMP_EV_TEXT_INPUT, jako Onboard na X11 pres
 * pristupnost). Metodu zadavani (input-method-v2) luxcomp nema: klavesy jdou dal pres wl_keyboard, ceske hacky
 * a mrtve klavesy resi aplikace sama (GTK si pri text-input-v3 nechava jednoduchy kontext se skladanim).
 * Pole aktivni = text input klienta zamereneho povrchu, ktery poslal enable (a ne disable). */
#define _GNU_SOURCE
#include <stdlib.h>
#include <time.h>
#include <wlr/types/wlr_compositor.h>
#include <wlr/types/wlr_seat.h>
#include <wlr/types/wlr_text_input_v3.h>
#include "internal.h"

struct text_input {
	struct wl_list link;
	struct wlr_text_input_v3 *wlr;
	struct wl_listener enable, commit, disable, destroy;
};

#define TAP_REPLY_MS 700	/* how long after a tap the application may report the text field */

static struct {
	struct wlr_text_input_manager_v3 *manager;
	struct wl_list inputs;
	bool active;		/* naposledy hlaseny stav */
	struct wl_client *tapped;	/* application tapped with a finger or a pen */
	int64_t tapped_at;
	struct wl_listener new_input, focus_change;
} ti;

static int64_t
now_ms(void)
{
	struct timespec ts;
	clock_gettime(CLOCK_MONOTONIC, &ts);
	return ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static void
update(void)
{
	bool active = false;
	struct text_input *i;
	wl_list_for_each(i, &ti.inputs, link) {
		if (i->wlr->current_enabled && i->wlr->focused_surface) {
			active = true;
		}
	}
	if (active != ti.active) {
		ti.active = active;
		emit(LUXCOMP_EV_TEXT_INPUT, 0, active, 0, 0);
	}
}

static bool
same_client(struct wlr_text_input_v3 *t, struct wlr_surface *surface)
{
	return surface && wl_resource_get_client(t->resource) == wl_resource_get_client(surface->resource);
}

/* Klavesnice presla na povrch jine aplikace: leave a enter. V ramci tehoz klienta (GTK 3 po dotyku do pole
 * ukaze uchyty vyberu jako vyskakovaci povrch a klavesnice na nej prejde) pole zustava aktivni. */
static void
enter_focused(struct text_input *i)
{
	struct wlr_surface *focus = comp.seat->keyboard_state.focused_surface;
	if (!same_client(i->wlr, focus)) {
		if (i->wlr->focused_surface) {
			wlr_text_input_v3_send_leave(i->wlr);
		}
		return;
	}
	if (!i->wlr->focused_surface) {
		wlr_text_input_v3_send_enter(i->wlr, focus);
	}
}

static void
on_enable(struct wl_listener *listener, void *data)
{
	update();
}

/* A tap into a field that is active already changes nothing, but the application confirms the field again.
 * It is reported once more, so the keyboard appears also in a window that opened with the cursor in a field. */
static void
on_commit(struct wl_listener *listener, void *data)
{
	struct text_input *i = wl_container_of(listener, i, commit);
	bool was_active = ti.active;
	update();
	bool tapped = ti.tapped == wl_resource_get_client(i->wlr->resource) && now_ms() - ti.tapped_at < TAP_REPLY_MS;
	if (was_active && ti.active && tapped) {
		ti.tapped = NULL;
		emit(LUXCOMP_EV_TEXT_INPUT, 0, 1, 0, 0);
	}
}

void
textinput_tapped(struct wlr_surface *surface)
{
	ti.tapped = wl_resource_get_client(surface->resource);
	ti.tapped_at = now_ms();
}

static void
on_disable(struct wl_listener *listener, void *data)
{
	update();
}

static void
on_destroy(struct wl_listener *listener, void *data)
{
	struct text_input *i = wl_container_of(listener, i, destroy);
	wl_list_remove(&i->enable.link);
	wl_list_remove(&i->commit.link);
	wl_list_remove(&i->disable.link);
	wl_list_remove(&i->destroy.link);
	wl_list_remove(&i->link);
	free(i);
	update();
}

static void
on_new_input(struct wl_listener *listener, void *data)
{
	struct wlr_text_input_v3 *wlr = data;
	if (wlr->seat != comp.seat) {
		return;
	}
	struct text_input *i = calloc(1, sizeof(*i));
	if (!i) {
		return;
	}
	i->wlr = wlr;
	i->enable.notify = on_enable;
	wl_signal_add(&wlr->events.enable, &i->enable);
	i->commit.notify = on_commit;
	wl_signal_add(&wlr->events.commit, &i->commit);
	i->disable.notify = on_disable;
	wl_signal_add(&wlr->events.disable, &i->disable);
	i->destroy.notify = on_destroy;
	wl_signal_add(&wlr->events.destroy, &i->destroy);
	wl_list_insert(&ti.inputs, &i->link);
	enter_focused(i);
}

static void
on_focus_change(struct wl_listener *listener, void *data)
{
	struct text_input *i;
	wl_list_for_each(i, &ti.inputs, link) {
		enter_focused(i);
	}
	update();
}

void
textinput_init(void)
{
	wl_list_init(&ti.inputs);
	ti.manager = wlr_text_input_manager_v3_create(comp.display);
	ti.new_input.notify = on_new_input;
	wl_signal_add(&ti.manager->events.new_text_input, &ti.new_input);
	ti.focus_change.notify = on_focus_change;
	wl_signal_add(&comp.seat->keyboard_state.events.focus_change, &ti.focus_change);
}

void
textinput_finish(void)
{
	wl_list_remove(&ti.new_input.link);
	wl_list_remove(&ti.focus_change.link);
}

int64_t
luxcomp_text_input_active(void)
{
	return ti.active;
}
