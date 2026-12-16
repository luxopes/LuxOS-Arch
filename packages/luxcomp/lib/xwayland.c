/*
 * XWayland na pozadani: server wlroots se spusti az s prvnim X11 klientem (lazy) a skonci
 * 10 s po poslednim. Spravovana X11 okna jsou obycejna okna (struct view, stejne udalosti
 * VIEW_* pro politiku: umisteni, zamereni, zahlavi). Okna override-redirect (menu, tooltipy)
 * politika nevidi; lezi nad okny na sve X poloze.
 */
#define _GNU_SOURCE
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <wlr/config.h>
#include "internal.h"

#ifndef LUXCOMP_LIBEXEC
#define LUXCOMP_LIBEXEC "/usr/lib/luxcomp"
#endif

#if WLR_HAS_XWAYLAND
#include <wlr/types/wlr_compositor.h>
#include <wlr/types/wlr_output_layout.h>
#include <wlr/types/wlr_scene.h>
#include <wlr/types/wlr_seat.h>
#include <wlr/types/wlr_xcursor_manager.h>
#include <wlr/xcursor.h>
#include <wlr/xwayland/server.h>
#include <wlr/xwayland/xwayland.h>

/* ---- spravovana okna ---- */

static void unmanaged(struct wlr_xwayland_surface *xs, bool mapped);
static void x_destroy(struct wl_listener *listener, void *data);

/* Spravovane okno, ktere je ve skutecnosti nabidka, tooltip, oznameni nebo ikona tazeni (_NET_WM_WINDOW_TYPE;
 * Java/Swing, Wine, starsi Tk a Motif je nedelaji override-redirect): patri na svou X polohu nad okna, bez
 * zahlavi, umisteni politikou, Docku a Alt+Tab - stejne jako override-redirect. Totez dok X11 (panel, Plank):
 * jeho _NET_WM_STRUT_PARTIAL ubere z pouzitelne plochy (xwayland_reserve) */
static bool
x_popup_type(struct wlr_xwayland_surface *xs)
{
	static const enum wlr_xwayland_net_wm_window_type popup[] = {
		WLR_XWAYLAND_NET_WM_WINDOW_TYPE_MENU, WLR_XWAYLAND_NET_WM_WINDOW_TYPE_DROPDOWN_MENU,
		WLR_XWAYLAND_NET_WM_WINDOW_TYPE_POPUP_MENU, WLR_XWAYLAND_NET_WM_WINDOW_TYPE_TOOLTIP,
		WLR_XWAYLAND_NET_WM_WINDOW_TYPE_NOTIFICATION, WLR_XWAYLAND_NET_WM_WINDOW_TYPE_COMBO,
		WLR_XWAYLAND_NET_WM_WINDOW_TYPE_DND, WLR_XWAYLAND_NET_WM_WINDOW_TYPE_DOCK,
	};
	for (size_t i = 0; i < sizeof(popup) / sizeof(*popup); i++) {
		if (wlr_xwayland_surface_has_window_type(xs, popup[i])) {
			return true;
		}
	}
	return false;
}

static void
x_map(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, map);
	struct wlr_xwayland_surface *xs = v->xsurface;
	if (x_popup_type(xs)) {
		/* typ je jisty az pri namapovani (vlastnost se nastavuje po vytvoreni okna) */
		x_destroy(&v->destroy, NULL);
		unmanaged(xs, true);
		return;
	}
	view_map_common(v);
}

static void
x_unmap(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, unmap);
	view_unmap_common(v);
}

static void
x_commit(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, commit);
	if (v->deco) {
		deco_update(v->deco);
	}
	view_size_changed(v);
}

static void
x_associate(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, x_associate);
	struct wlr_surface *s = v->xsurface->surface;
	v->surface_tree = wlr_scene_subsurface_tree_create(v->body, s);
	tree_track(&v->surface_tree);
	v->map.notify = x_map;
	wl_signal_add(&s->events.map, &v->map);
	v->unmap.notify = x_unmap;
	wl_signal_add(&s->events.unmap, &v->unmap);
	v->commit.notify = x_commit;
	wl_signal_add(&s->events.commit, &v->commit);
	/* Xwayland obcas nakresli okno driv, nez ho wlroots spoji s X oknem (dialog namapovany hned po hlavnim
	 * okne); dalsi commit uz nepride a wlroots by povrch s bufferem nikdy nenamapoval */
	if (wlr_surface_has_buffer(s)) {
		wlr_surface_map(s);
	}
}

static void
x_dissociate(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, x_dissociate);
	if (v->mapped) {
		view_unmap_common(v);
	}
	wl_list_remove(&v->map.link);
	wl_list_remove(&v->unmap.link);
	wl_list_remove(&v->commit.link);
	v->map.notify = NULL;
	if (v->surface_tree) {
		wlr_scene_node_destroy(&v->surface_tree->node);
	}
}

/* Velikost si X klient urci sam, polohu az politika pri VIEW_MAP. Namapovane okno bez naseho zahlavi se smi i
 * posunout (hra vlozena do editoru Godot, kterou editor drzi nad svym panelem). Okno na celou obrazovku nebo
 * maximalizovane drzi rozmery od nas: editor Godot po Alt+Tab zada puvodni velikost a hra by zustala mala v rohu */
static void
x_configure(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, x_configure);
	struct wlr_xwayland_surface_configure_event *e = data;
	struct wlr_xwayland_surface *xs = v->xsurface;
	if (v->mapped && (xs->fullscreen || (xs->maximized_horz && xs->maximized_vert))) {
		wlr_xwayland_surface_configure(xs, v->x, v->y, xs->width, xs->height);
	} else if (v->mapped) {
		if (!v->decorated && (e->mask & (XCB_CONFIG_WINDOW_X | XCB_CONFIG_WINDOW_Y))) {
			luxcomp_view_move(v->id, e->x, e->y);
		}
		wlr_xwayland_surface_configure(xs, v->x, v->y, e->width, e->height);
	} else {
		v->x = e->x;
		v->y = e->y;
		wlr_xwayland_surface_configure(v->xsurface, e->x, e->y, e->width, e->height);
	}
}

static void
x_request_move(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, request_move);
	/* _NET_WM_MOVERESIZE nema serial: staci stisk drzeny v okne */
	if (!input_press_held(v, 0, false)) {
		return;
	}
	emit(LUXCOMP_EV_VIEW_REQUEST, v->id, LUXCOMP_REQ_MOVE, 0, 0);
}

static void
x_request_resize(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, request_resize);
	if (!input_press_held(v, 0, false)) {
		return;
	}
	struct wlr_xwayland_resize_event *e = data;
	emit(LUXCOMP_EV_VIEW_REQUEST, v->id, LUXCOMP_REQ_RESIZE, e->edges, 0);
}

/* xsurface uz drzi pozadovany stav (_NET_WM_STATE) */
static void
x_request_maximize(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, request_maximize);
	struct wlr_xwayland_surface *xs = v->xsurface;
	emit(LUXCOMP_EV_VIEW_REQUEST, v->id, LUXCOMP_REQ_MAXIMIZE,
		xs->maximized_horz || xs->maximized_vert, 0);
}

static void
x_request_fullscreen(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, request_fullscreen);
	emit(LUXCOMP_EV_VIEW_REQUEST, v->id, LUXCOMP_REQ_FULLSCREEN, v->xsurface->fullscreen, 0);
}

static void
x_request_minimize(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, request_minimize);
	struct wlr_xwayland_minimize_event *e = data;
	emit(LUXCOMP_EV_VIEW_REQUEST, v->id, LUXCOMP_REQ_MINIMIZE, e->minimize, 0);
}

static void
x_request_activate(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, x_activate);
	if (v->mapped) {
		emit(LUXCOMP_EV_VIEW_REQUEST, v->id, LUXCOMP_REQ_ACTIVATE, LUXCOMP_ORIGIN_CLIENT, 0);
	}
}

static void
x_set_title(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, set_title);
	if (v->deco) {
		deco_update(v->deco);
	}
	foreign_update(v);
	emit(LUXCOMP_EV_VIEW_TITLE, v->id, 0, 0, 0);
}

static void
x_set_class(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, set_app_id);
	foreign_update(v);
	emit(LUXCOMP_EV_VIEW_APP_ID, v->id, 0, 0, 0);
}

/* _MOTIF_WM_HINTS: okno s vlastnim zahlavim (Chrome, Steam) nechce nase */
static void
x_set_decorations(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, x_decorations);
	bool server = v->xsurface->decorations == WLR_XWAYLAND_SURFACE_DECORATIONS_ALL;
	emit(LUXCOMP_EV_VIEW_REQUEST, v->id, LUXCOMP_REQ_DECORATION, server, 0);
}

/* Okno prepnute na override-redirect az po vytvoreni (XChangeWindowAttributes pred namapovanim, Wine) uz neni
 * spravovane: wlroots by pri preskladani spadl (assert v wlr_xwayland_surface_restack) */
static void
x_set_override_redirect(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, x_override);
	struct wlr_xwayland_surface *xs = v->xsurface;
	bool mapped = xs->surface && xs->surface->mapped;
	x_destroy(&v->destroy, NULL);
	unmanaged(xs, mapped);
}

/* wlroots cte _NET_WM_STATE az pri pripojeni povrchu, ale uz pri MapNotify (set_withdrawn) do vlastnosti
 * zapise svuj stav. Kdyz hra (Wine/Proton) nastavi FULLSCREEN pred namapovanim driv, nez xwm zacne sledovat
 * zmeny vlastnosti okna (vytizeny pocitac), zapis ji prepise a hra zustane v malem okne (issue #7). Stav
 * se proto precte uz pri zadosti o namapovani, pred timto zapisem; jen se doplni, nic se nerusi. */
enum { NET_WM_STATE, STATE_FULLSCREEN, STATE_MAX_VERT, STATE_MAX_HORZ, STATE_ATOMS };

static void
x_map_request(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, x_map_request);
	struct wlr_xwayland_surface *xs = v->xsurface;
	xcb_connection_t *c = wlr_xwayland_get_xwm_connection(comp.xwayland);
	static xcb_atom_t atoms[STATE_ATOMS];
	static const char *const names[STATE_ATOMS] = { "_NET_WM_STATE", "_NET_WM_STATE_FULLSCREEN",
		"_NET_WM_STATE_MAXIMIZED_VERT", "_NET_WM_STATE_MAXIMIZED_HORZ" };
	if (!c) {
		return;
	}
	for (int i = 0; i < STATE_ATOMS && !atoms[STATE_ATOMS - 1]; i++) {
		xcb_intern_atom_reply_t *r = xcb_intern_atom_reply(c,
			xcb_intern_atom(c, 0, strlen(names[i]), names[i]), NULL);
		if (!r) {
			return;
		}
		atoms[i] = r->atom;
		free(r);
	}
	xcb_get_property_reply_t *r = xcb_get_property_reply(c,
		xcb_get_property(c, 0, xs->window_id, atoms[NET_WM_STATE], XCB_ATOM_ATOM, 0, 64), NULL);
	if (!r) {
		return;
	}
	if (r->type == XCB_ATOM_ATOM && r->format == 32) {
		const xcb_atom_t *a = xcb_get_property_value(r);
		int n = xcb_get_property_value_length(r) / (int)sizeof(*a);
		for (int i = 0; i < n; i++) {
			xs->fullscreen |= a[i] == atoms[STATE_FULLSCREEN];
			xs->maximized_vert |= a[i] == atoms[STATE_MAX_VERT];
			xs->maximized_horz |= a[i] == atoms[STATE_MAX_HORZ];
		}
	}
	free(r);
}

static void
x_destroy(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, destroy);
	if (v->map.notify) {
		x_dissociate(&v->x_dissociate, NULL);
	}
	struct wl_listener *ls[] = { &v->destroy, &v->x_associate, &v->x_dissociate,
		&v->x_configure, &v->request_move, &v->request_resize, &v->request_maximize,
		&v->request_fullscreen, &v->request_minimize, &v->x_activate, &v->set_title,
		&v->set_app_id, &v->x_decorations, &v->x_override, &v->x_map_request };
	for (size_t i = 0; i < sizeof(ls) / sizeof(*ls); i++) {
		wl_list_remove(&ls[i]->link);
	}
	v->xsurface->data = NULL;
	view_destroy_common(v);
}

static void
manage(struct wlr_xwayland_surface *xs)
{
	struct view *v = view_create();
	v->xsurface = xs;
	xs->data = v;
	struct {
		struct wl_signal *signal;
		struct wl_listener *listener;
		wl_notify_func_t fn;
	} ls[] = {
		{ &xs->events.destroy, &v->destroy, x_destroy },
		{ &xs->events.associate, &v->x_associate, x_associate },
		{ &xs->events.dissociate, &v->x_dissociate, x_dissociate },
		{ &xs->events.request_configure, &v->x_configure, x_configure },
		{ &xs->events.request_move, &v->request_move, x_request_move },
		{ &xs->events.request_resize, &v->request_resize, x_request_resize },
		{ &xs->events.request_maximize, &v->request_maximize, x_request_maximize },
		{ &xs->events.request_fullscreen, &v->request_fullscreen, x_request_fullscreen },
		{ &xs->events.request_minimize, &v->request_minimize, x_request_minimize },
		{ &xs->events.request_activate, &v->x_activate, x_request_activate },
		{ &xs->events.set_title, &v->set_title, x_set_title },
		{ &xs->events.set_class, &v->set_app_id, x_set_class },
		{ &xs->events.set_decorations, &v->x_decorations, x_set_decorations },
		{ &xs->events.set_override_redirect, &v->x_override, x_set_override_redirect },
		{ &xs->events.map_request, &v->x_map_request, x_map_request },
	};
	for (size_t i = 0; i < sizeof(ls) / sizeof(*ls); i++) {
		ls[i].listener->notify = ls[i].fn;
		wl_signal_add(ls[i].signal, ls[i].listener);
	}
	if (xs->surface) {
		x_associate(&v->x_associate, NULL);
	}
	luxcomp_view_set_decorated(v->id, xs->decorations == WLR_XWAYLAND_SURFACE_DECORATIONS_ALL);
	struct view *parent = xs->parent ? xs->parent->data : NULL;
	emit(LUXCOMP_EV_VIEW_NEW, v->id, parent ? parent->id : 0, 0, 0);
}

/* ---- override-redirect (menu, tooltip, drag ikona) ---- */

struct unmanaged {
	struct wlr_xwayland_surface *xs;
	struct wlr_scene_tree *tree;
	struct wl_list link;	/* unmanaged_list */
	struct wl_listener associate, dissociate, map, unmap, geometry, configure, strut, override, destroy;
};

static struct wl_list unmanaged_list = { &unmanaged_list, &unmanaged_list };

/* Okraj vyhrazeny okny X11 (_NET_WM_STRUT_PARTIAL) se pocita pri kazdem rozvrzeni vrstev; tady jen podnet */
static void
struts_changed(struct unmanaged *u)
{
	if (u->xs->strut_partial) {
		layers_arrange_all();
	}
}

/* Pouzitelna plocha vystupu bez okraju vyhrazenych namapovanymi doky X11. Okraje se meri od okraje korenoveho
 * okna X (0,0 az pravy dolni roh rozvrzeni) a plati jen pro vystup, ktery dany okraj korene opravdu tvori. */
void
xwayland_reserve(const struct wlr_box *full, struct wlr_box *usable)
{
	struct wlr_box root;
	wlr_output_layout_get_box(comp.layout, NULL, &root);
	int right = root.x + root.width, bottom = root.y + root.height;
	struct unmanaged *u;
	wl_list_for_each(u, &unmanaged_list, link) {
		const xcb_ewmh_wm_strut_partial_t *st = u->xs->strut_partial;
		if (!st || !u->tree) {
			continue;
		}
		int x0 = usable->x, y0 = usable->y, x1 = usable->x + usable->width, y1 = usable->y + usable->height;
		/* rozsah podel okraje; 0..0 = stary _NET_WM_STRUT pres celou delku */
		bool top = st->top > 0 && (st->top_end_x == 0 || (int)st->top_end_x >= full->x)
			&& (int)st->top_start_x < full->x + full->width && full->y < (int)st->top;
		bool down = st->bottom > 0 && (st->bottom_end_x == 0 || (int)st->bottom_end_x >= full->x)
			&& (int)st->bottom_start_x < full->x + full->width && full->y + full->height > bottom - (int)st->bottom;
		bool left = st->left > 0 && (st->left_end_y == 0 || (int)st->left_end_y >= full->y)
			&& (int)st->left_start_y < full->y + full->height && full->x < (int)st->left;
		bool rgt = st->right > 0 && (st->right_end_y == 0 || (int)st->right_end_y >= full->y)
			&& (int)st->right_start_y < full->y + full->height && full->x + full->width > right - (int)st->right;
		if (top && (int)st->top > y0) {
			y0 = st->top;
		}
		if (down && bottom - (int)st->bottom < y1) {
			y1 = bottom - st->bottom;
		}
		if (left && (int)st->left > x0) {
			x0 = st->left;
		}
		if (rgt && right - (int)st->right < x1) {
			x1 = right - st->right;
		}
		/* dok, ktery by vzal skoro celou obrazovku, je chyba klienta: ignorovat */
		if (x1 - x0 >= full->width / 4 && y1 - y0 >= full->height / 4) {
			*usable = (struct wlr_box){ x0, y0, x1 - x0, y1 - y0 };
		}
	}
}

/* Okno pres cely monitor (hra ve Wine s oknem override-redirect) patri nad listu a okna na cele obrazovce,
 * jako pod X11; menu a tooltipy zustavaji pod listou */
static bool
um_covers_output(struct wlr_xwayland_surface *xs)
{
	struct output *o = output_at(xs->x + xs->width / 2.0, xs->y + xs->height / 2.0);
	if (!o) {
		return false;
	}
	struct wlr_box out;
	wlr_output_layout_get_box(comp.layout, o->wlr_output, &out);
	return xs->x <= out.x && xs->y <= out.y && xs->x + xs->width >= out.x + out.width
		&& xs->y + xs->height >= out.y + out.height;
}

static void
um_place(struct unmanaged *u)
{
	if (!u->tree) {
		return;
	}
	wlr_scene_node_set_position(&u->tree->node, u->xs->x, u->xs->y);
	struct wlr_scene_tree *parent = um_covers_output(u->xs) ? comp.fullscreen : comp.unmanaged;
	if (u->tree->node.parent != parent) {
		wlr_scene_node_reparent(&u->tree->node, parent);
		wlr_scene_node_raise_to_top(&u->tree->node);
	}
}

static void
um_map(struct wl_listener *listener, void *data)
{
	struct unmanaged *u = wl_container_of(listener, u, map);
	if (u->tree) {
		/* prevod ze spravovaneho okna uvnitr teze udalosti map: posluchac pridany behem ni zavolan podruhe */
		return;
	}
	u->tree = wlr_scene_subsurface_tree_create(comp.unmanaged, u->xs->surface);
	tree_track(&u->tree);
	um_place(u);
	struts_changed(u);
	if (wlr_xwayland_surface_override_redirect_wants_focus(u->xs)) {
		seat_focus_surface(u->xs->surface);
	}
	cursor_rebase();
}

static void
um_unmap(struct wl_listener *listener, void *data)
{
	struct unmanaged *u = wl_container_of(listener, u, unmap);
	if (u->tree) {
		wlr_scene_node_destroy(&u->tree->node);
	}
	struts_changed(u);
	if (comp.seat->keyboard_state.focused_surface == u->xs->surface) {
		luxcomp_view_focus(comp.focused ? comp.focused->id : 0);
	}
	cursor_rebase();
}

static void
um_associate(struct wl_listener *listener, void *data)
{
	struct unmanaged *u = wl_container_of(listener, u, associate);
	u->map.notify = um_map;
	wl_signal_add(&u->xs->surface->events.map, &u->map);
	u->unmap.notify = um_unmap;
	wl_signal_add(&u->xs->surface->events.unmap, &u->unmap);
}

static void
um_dissociate(struct wl_listener *listener, void *data)
{
	struct unmanaged *u = wl_container_of(listener, u, dissociate);
	if (u->xs->surface->mapped) {
		um_unmap(&u->unmap, NULL);
	}
	wl_list_remove(&u->map.link);
	wl_list_remove(&u->unmap.link);
	u->map.notify = NULL;
}

static void
um_geometry(struct wl_listener *listener, void *data)
{
	struct unmanaged *u = wl_container_of(listener, u, geometry);
	um_place(u);
}

static void
um_strut(struct wl_listener *listener, void *data)
{
	layers_arrange_all();
}

static void um_destroy(struct wl_listener *listener, void *data);

/* Okno bez override-redirect po novem namapovani (aplikace ho skryla, zrusila priznak a ukazala znovu):
 * od ted je spravovane jako kazde jine */
static void
um_override(struct wl_listener *listener, void *data)
{
	struct unmanaged *u = wl_container_of(listener, u, override);
	struct wlr_xwayland_surface *xs = u->xs;
	if (xs->override_redirect) {
		return;
	}
	bool mapped = xs->surface && xs->surface->mapped;
	um_destroy(&u->destroy, NULL);
	manage(xs);
	struct view *v = xs->data;
	if (mapped && v && v->map.notify) {
		x_map(&v->map, NULL);
	}
}

static void
um_configure(struct wl_listener *listener, void *data)
{
	struct unmanaged *u = wl_container_of(listener, u, configure);
	struct wlr_xwayland_surface_configure_event *e = data;
	wlr_xwayland_surface_configure(u->xs, e->x, e->y, e->width, e->height);
	um_place(u);
}

static void
um_destroy(struct wl_listener *listener, void *data)
{
	struct unmanaged *u = wl_container_of(listener, u, destroy);
	bool strut = u->xs->strut_partial != NULL;
	if (u->map.notify) {
		um_dissociate(&u->dissociate, NULL);
	}
	wl_list_remove(&u->associate.link);
	wl_list_remove(&u->dissociate.link);
	wl_list_remove(&u->geometry.link);
	wl_list_remove(&u->configure.link);
	wl_list_remove(&u->strut.link);
	wl_list_remove(&u->override.link);
	wl_list_remove(&u->destroy.link);
	wl_list_remove(&u->link);
	free(u);
	if (strut) {
		layers_arrange_all();
	}
}

static void
unmanaged(struct wlr_xwayland_surface *xs, bool mapped)
{
	struct unmanaged *u = calloc(1, sizeof(*u));
	u->xs = xs;
	u->associate.notify = um_associate;
	wl_signal_add(&xs->events.associate, &u->associate);
	u->dissociate.notify = um_dissociate;
	wl_signal_add(&xs->events.dissociate, &u->dissociate);
	u->geometry.notify = um_geometry;
	wl_signal_add(&xs->events.set_geometry, &u->geometry);
	u->configure.notify = um_configure;
	wl_signal_add(&xs->events.request_configure, &u->configure);
	u->strut.notify = um_strut;
	wl_signal_add(&xs->events.set_strut_partial, &u->strut);
	u->override.notify = um_override;
	wl_signal_add(&xs->events.set_override_redirect, &u->override);
	wl_list_insert(&unmanaged_list, &u->link);
	u->destroy.notify = um_destroy;
	wl_signal_add(&xs->events.destroy, &u->destroy);
	if (xs->surface) {
		um_associate(&u->associate, NULL);
	}
	if (mapped) {
		um_map(&u->map, NULL);
	}
}

static void
new_surface(struct wl_listener *listener, void *data)
{
	struct wlr_xwayland_surface *xs = data;
	if (xs->override_redirect) {
		unmanaged(xs, false);
	} else {
		manage(xs);
	}
}

static void
ready(struct wl_listener *listener, void *data)
{
	wlr_xwayland_set_seat(comp.xwayland, comp.seat);
}

/* Poradi X oken jako ve scene (XQueryTree, _NET_CLIENT_LIST_STACKING): Wine, Java a starsi toolkity podle nej
 * hledaji okno pod ukazatelem a skladaji vlastni okna. Odspodu nahoru: plochy, vrstva nad okny, cela obrazovka;
 * kazde okno jde nad vsechna predchozi. */
void
xwayland_restack(void)
{
	if (!comp.xwayland) {
		return;
	}
	struct wlr_scene_tree *trees[64];
	size_t n = 0;
	struct workspace *ws;
	wl_list_for_each(ws, &comp.workspaces, link) {
		if (n < 62) {
			trees[n++] = ws->tree;
		}
	}
	trees[n++] = comp.above;
	trees[n++] = comp.fullscreen;
	for (size_t i = 0; i < n; i++) {
		struct wlr_scene_node *node;
		wl_list_for_each(node, &trees[i]->children, link) {
			struct view *v = node->data;
			if (v && v->kind == KIND_VIEW && v->xsurface && !v->xsurface->override_redirect) {
				wlr_xwayland_surface_restack(v->xsurface, NULL, XCB_STACK_MODE_ABOVE);
			}
		}
	}
}

/* Kurzor korenoveho okna: X11 okna bez vlastniho kurzoru (i vzdalena pres ssh -X) by jinak ukazovala krizek
 * X serveru. wlroots si buffer drzi a pouzije ho i pro X server, ktery se teprve spusti. */
void
xwayland_root_cursor(void)
{
	if (!comp.xwayland) {
		return;
	}
	wlr_xcursor_manager_load(comp.cursor_mgr, 1);
	struct wlr_xcursor *xc = wlr_xcursor_manager_get_xcursor(comp.cursor_mgr, "default", 1);
	if (xc) {
		struct wlr_xcursor_image *image = xc->images[0];
		wlr_xwayland_set_cursor(comp.xwayland, wlr_xcursor_image_get_buffer(image),
			image->hotspot_x, image->hotspot_y);
	}
}

int64_t
luxcomp_xwayland_start(void)
{
	if (comp.xwayland) {
		return 0;
	}
	const char *wrapper = getenv("LUXCOMP_XWAYLAND_WRAPPER");
	wrapper = wrapper ? wrapper : LUXCOMP_LIBEXEC "/xwayland-sw";
	if (comp.software && access(wrapper, X_OK) == 0) {
		/* bez 3D jen -glamor off: glamor by nacetl EGL a Mesu (~45 MB) a stejne spadl na shm */
		const char *real = getenv("WLR_XWAYLAND");
		setenv("LUXCOMP_XWAYLAND", real ? real : "/usr/bin/Xwayland", 1);
		setenv("WLR_XWAYLAND", wrapper, 1);
	}
	comp.xwayland = wlr_xwayland_create(comp.display, comp.compositor, true);
	if (!comp.xwayland) {
		return -1;
	}
	comp.xwayland_surface.notify = new_surface;
	wl_signal_add(&comp.xwayland->events.new_surface, &comp.xwayland_surface);
	comp.xwayland_ready.notify = ready;
	wl_signal_add(&comp.xwayland->events.ready, &comp.xwayland_ready);
	xwayland_root_cursor();
	setenv("DISPLAY", comp.xwayland->display_name, 1);
	return 0;
}

const char *
luxcomp_xwayland_display(void)
{
	return comp.xwayland ? comp.xwayland->display_name : NULL;
}

/* PID zjistit nejde: wlroots spousti Xwayland dvojitym forkem a vsechny jeho sokety jsou
 * socketpair vytvorene nami (SO_PEERCRED ukaze nas) */
int64_t
luxcomp_xwayland_running(void)
{
	return comp.xwayland && comp.xwayland->server && comp.xwayland->server->client;
}

void
xwayland_finish(void)
{
	if (comp.xwayland) {
		wl_list_remove(&comp.xwayland_surface.link);
		wl_list_remove(&comp.xwayland_ready.link);
		wlr_xwayland_destroy(comp.xwayland);
		comp.xwayland = NULL;
	}
}

#else

int64_t luxcomp_xwayland_start(void) { return -1; }
const char *luxcomp_xwayland_display(void) { return NULL; }
int64_t luxcomp_xwayland_running(void) { return 0; }
void xwayland_finish(void) { }
void xwayland_root_cursor(void) { }
void xwayland_reserve(const struct wlr_box *full, struct wlr_box *usable) { }
void xwayland_restack(void) { }

#endif
