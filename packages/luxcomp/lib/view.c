/* Okna (xdg toplevel), popupy a API pro okna */
#define _GNU_SOURCE
#include <inttypes.h>
#include <stdlib.h>
#include <string.h>
#include <wlr/config.h>
#include <wlr/types/wlr_layer_shell_v1.h>
#include <wlr/types/wlr_output_layout.h>
#include <wlr/types/wlr_scene.h>
#include <wlr/types/wlr_seat.h>
#include <wlr/types/wlr_server_decoration.h>
#include <wlr/types/wlr_security_context_v1.h>
#include <wlr/types/wlr_xdg_decoration_v1.h>
#include <wlr/types/wlr_xdg_foreign_registry.h>
#include <wlr/types/wlr_xdg_foreign_v1.h>
#include <wlr/types/wlr_xdg_foreign_v2.h>
#include <wlr/types/wlr_xdg_shell.h>
#include <wlr/util/edges.h>
#include <wlr/util/log.h>
#if WLR_HAS_XWAYLAND
#include <wlr/xwayland/xwayland.h>
#else
#define wlr_xwayland_surface_configure(...)
#define wlr_xwayland_surface_activate(...)
#define wlr_xwayland_surface_set_fullscreen(...)
#define wlr_xwayland_surface_set_maximized(...)
#define wlr_xwayland_surface_set_minimized(...)
#define wlr_xwayland_surface_close(...)
#endif
#include "internal.h"

static const struct wlr_security_context_v1_state *view_sandbox(struct view *v);
static void check_client_decoration(struct view *v, bool mapping);
static void request(struct view *v, int64_t what, int64_t arg);

struct view *
view_by_id(int64_t id)
{
	struct view *v;
	wl_list_for_each(v, &comp.views_list, link) {
		if (v->id == id) {
			return v;
		}
	}
	return NULL;
}

static struct view *
view_from_toplevel(struct wlr_xdg_toplevel *t)
{
	struct view *v;
	wl_list_for_each(v, &comp.views_list, link) {
		if (t && v->toplevel == t) {
			return v;
		}
	}
	return NULL;
}

struct wlr_surface *
view_surface(struct view *v)
{
	return v->toplevel ? v->toplevel->base->surface : v->xsurface->surface;
}

int
view_width(struct view *v)
{
	return v->toplevel ? v->toplevel->base->geometry.width : v->xsurface->width;
}

int
view_height(struct view *v)
{
	return v->toplevel ? v->toplevel->base->geometry.height : v->xsurface->height;
}

struct view *
view_from_surface(struct wlr_surface *surface)
{
	if (!surface) {
		return NULL;
	}
	surface = wlr_surface_get_root_surface(surface);
	struct wlr_xdg_toplevel *t = wlr_xdg_toplevel_try_from_wlr_surface(surface);
	if (t) {
		return view_from_toplevel(t);
	}
	struct view *v;
	wl_list_for_each(v, &comp.views_list, link) {
		if (v->xsurface && v->xsurface->surface == surface) {
			return v;
		}
	}
	return NULL;
}

/* Strom povrchu (wlr_scene_subsurface_tree) zanikne sam s povrchem a poradi vuci nasim
 * udalostem (dissociate, destroy role) neni dane; ukazatel na nej se pak vynuluje */
struct tree_ref {
	struct wlr_scene_tree **ptr;
	struct wl_listener destroy;
};

static void
tree_ref_destroy(struct wl_listener *listener, void *data)
{
	struct tree_ref *r = wl_container_of(listener, r, destroy);
	*r->ptr = NULL;
	wl_list_remove(&r->destroy.link);
	free(r);
}

void
tree_track(struct wlr_scene_tree **ptr)
{
	struct tree_ref *r = calloc(1, sizeof(*r));
	if (!r) {
		return;
	}
	r->ptr = ptr;
	r->destroy.notify = tree_ref_destroy;
	wl_signal_add(&(*ptr)->node.events.destroy, &r->destroy);
}

bool
view_shown(struct view *v)
{
	return v->mapped && v->visible && v->workspace->shown;
}

static struct wlr_scene_tree *
parent_tree(struct view *v)
{
	switch (v->layer) {
	case LUXCOMP_LAYER_ABOVE: return comp.above;
	case LUXCOMP_LAYER_FULLSCREEN: return comp.fullscreen;
	default: return v->workspace->tree;
	}
}

void
view_update_enabled(struct view *v)
{
	/* mimo vrstvu NORMAL okno neschova strom plochy, tak to hlidame tady */
	bool on = v->mapped && v->visible
		&& (v->layer == LUXCOMP_LAYER_NORMAL || v->workspace->shown);
	wlr_scene_node_set_enabled(&v->tree->node, on);
	idle_update();
}

static void
apply_decoration_mode(struct view *v)
{
	if (v->xdg_deco && v->toplevel->base->initialized) {
		wlr_xdg_toplevel_decoration_v1_set_mode(v->xdg_deco, v->decorated
			? WLR_XDG_TOPLEVEL_DECORATION_V1_MODE_SERVER_SIDE
			: WLR_XDG_TOPLEVEL_DECORATION_V1_MODE_CLIENT_SIDE);
	}
}

static void
view_commit(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, commit);
	struct wlr_xdg_surface *base = v->toplevel->base;
	if (base->initial_commit) {
		/* velikost vybere klient, okno umisti politika pri VIEW_MAP */
		wlr_xdg_toplevel_set_size(v->toplevel, 0, 0);
		wlr_xdg_toplevel_set_wm_capabilities(v->toplevel,
			WLR_XDG_TOPLEVEL_WM_CAPABILITIES_MAXIMIZE
			| WLR_XDG_TOPLEVEL_WM_CAPABILITIES_FULLSCREEN
			| WLR_XDG_TOPLEVEL_WM_CAPABILITIES_MINIMIZE);
		apply_decoration_mode(v);
		/* hra nebo prehravac chce celou obrazovku uz od startu (SDL, mpv --fs): prvni buffer v plne velikosti */
		if (v->toplevel->requested.fullscreen) {
			request(v, LUXCOMP_REQ_FULLSCREEN, 1);
		}
		if (v->toplevel->requested.maximized) {
			request(v, LUXCOMP_REQ_MAXIMIZE, 1);
		}
		return;
	}
	if (v->mapped && v->decorated) {
		check_client_decoration(v, false);
	}
	if (v->deco) {
		deco_update(v->deco);
	}
	foreign_capture_clip(v);
	gaming_view_commit(v);
	view_size_changed(v);
}

/* Po commitu: velikost, kterou si klient zvolil sam, politika potrebuje (Dock uhyba zamerenemu oknu).
 * Behem tazeni ne, konec tazeni hlasi uvolneni tlacitka. */
void
view_size_changed(struct view *v)
{
	int w = view_width(v), h = view_height(v);
	if (!v->mapped || comp.grab_view == v || (w == v->last_w && h == v->last_h)) {
		return;
	}
	v->last_w = w;
	v->last_h = h;
	emit(LUXCOMP_EV_VIEW_SIZE, v->id, w, h, 0);
	cursor_rebase();
}

void
view_map_common(struct view *v)
{
	check_client_decoration(v, true);
	/* i okno s vlastnim zahlavim dostane stin a zaoblene rohy */
	if (!v->deco) {
		v->deco = deco_create(v);
	}
	v->mapped = true;
	v->visible = true;
	wl_list_remove(&v->link);
	wl_list_insert(&comp.views_list, &v->link);
	wlr_scene_node_raise_to_top(&v->tree->node);
	view_update_enabled(v);
	xwayland_restack();
	foreign_map(v);
	launch_window_mapped();
	v->last_w = view_width(v);
	v->last_h = view_height(v);
	emit(LUXCOMP_EV_VIEW_MAP, v->id, v->last_w, v->last_h, 0);
	/* okno se objevilo pod stojicim kurzorem (greeter, dialog): bez toho by dostalo ukazatel az po
	 * pohybu mysi a prvni klik by sel jinam */
	cursor_rebase();
}

static void
view_map(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, map);
	view_map_common(v);
}

void
view_unmap_common(struct view *v)
{
	v->mapped = false;
	foreign_unmap(v);
	view_update_enabled(v);
	if (comp.grab_view == v) {
		comp.grab = GRAB_NONE;
		comp.grab_view = NULL;
	}
	if (comp.focused == v) {
		comp.focused = NULL;
	}
	emit(LUXCOMP_EV_VIEW_UNMAP, v->id, 0, 0, 0);
	cursor_rebase();
}

static void
view_unmap(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, unmap);
	view_unmap_common(v);
}

struct view *
view_create(void)
{
	struct view *v = calloc(1, sizeof(*v));
	if (!v) {
		return NULL;
	}
	v->kind = KIND_VIEW;
	v->id = ++comp.next_id;
	v->workspace = comp.default_ws;
	v->tree = wlr_scene_tree_create(v->workspace->tree);
	v->tree->node.data = v;
	v->body = wlr_scene_tree_create(v->tree);
	wlr_scene_node_set_enabled(&v->tree->node, false);
	wl_list_insert(&comp.views_list, &v->link);
	return v;
}

void
view_destroy_common(struct view *v)
{
	emit(LUXCOMP_EV_VIEW_DESTROY, v->id, 0, 0, 0);
	if (v->mapped) {
		foreign_unmap(v);
	}
	wl_list_remove(&v->link);
	if (v->deco) {
		deco_destroy(v->deco);
	}
	wlr_scene_node_destroy(&v->tree->node);
	blur_destroy(v->material);
	free(v->badge);
	free(v->app_id_override);
	free(v->title_override);
	free(v);
}

static void
view_destroy(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, destroy);
	wl_list_remove(&v->map.link);
	wl_list_remove(&v->unmap.link);
	wl_list_remove(&v->commit.link);
	wl_list_remove(&v->destroy.link);
	wl_list_remove(&v->request_move.link);
	wl_list_remove(&v->request_resize.link);
	wl_list_remove(&v->request_maximize.link);
	wl_list_remove(&v->request_fullscreen.link);
	wl_list_remove(&v->request_minimize.link);
	wl_list_remove(&v->set_title.link);
	wl_list_remove(&v->set_app_id.link);
	if (v->xdg_deco) {
		wl_list_remove(&v->deco_request_mode.link);
		wl_list_remove(&v->deco_destroy.link);
	}
	view_destroy_common(v);
}

/* Na pozadavky klienta se musi vzdy odpovedet configure, i kdyz je politika ignoruje */
static void
request(struct view *v, int64_t what, int64_t arg)
{
	emit(LUXCOMP_EV_VIEW_REQUEST, v->id, what, arg, 0);
	if (v->toplevel->base->initialized) {
		wlr_xdg_surface_schedule_configure(v->toplevel->base);
	}
}

static void
request_move(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, request_move);
	struct wlr_xdg_toplevel_move_event *event = data;
	if (!input_press_held(v, event->serial, true)) {
		wlr_log(WLR_DEBUG, "luxcomp: move of view %" PRId64 " without a held press refused", v->id);
		return;
	}
	emit(LUXCOMP_EV_VIEW_REQUEST, v->id, LUXCOMP_REQ_MOVE, 0, 0);
}

static void
request_resize(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, request_resize);
	struct wlr_xdg_toplevel_resize_event *event = data;
	if (!input_press_held(v, event->serial, true)) {
		wlr_log(WLR_DEBUG, "luxcomp: resize of view %" PRId64 " without a held press refused", v->id);
		return;
	}
	/* WLR_EDGE_* ma stejne hodnoty jako LUXCOMP_EDGE_* */
	emit(LUXCOMP_EV_VIEW_REQUEST, v->id, LUXCOMP_REQ_RESIZE, event->edges, 0);
}

static void
request_maximize(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, request_maximize);
	/* the state cannot be sent before the first commit; view_commit repeats the request then */
	if (v->toplevel->base->initialized) {
		request(v, LUXCOMP_REQ_MAXIMIZE, v->toplevel->requested.maximized);
	}
}

static void
request_fullscreen(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, request_fullscreen);
	/* pred prvnim commitem nejde stav poslat; pozadavek se zopakuje pri nem (view_commit) */
	if (v->toplevel->base->initialized) {
		request(v, LUXCOMP_REQ_FULLSCREEN, v->toplevel->requested.fullscreen);
	}
}

static void
request_minimize(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, request_minimize);
	request(v, LUXCOMP_REQ_MINIMIZE, 1);
}

static void
set_title(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, set_title);
	if (v->deco) {
		deco_update(v->deco);
	}
	foreign_update(v);
	emit(LUXCOMP_EV_VIEW_TITLE, v->id, 0, 0, 0);
}

static void
set_app_id(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, set_app_id);
	foreign_update(v);
	emit(LUXCOMP_EV_VIEW_APP_ID, v->id, 0, 0, 0);
}

static void
new_toplevel(struct wl_listener *listener, void *data)
{
	struct wlr_xdg_toplevel *toplevel = data;
	struct view *v = view_create();
	v->toplevel = toplevel;
	v->surface_tree = wlr_scene_xdg_surface_create(v->body, toplevel->base);
	toplevel->base->data = v->surface_tree;	/* rodic pro popupy */

	struct wlr_surface *s = toplevel->base->surface;
	v->map.notify = view_map;
	wl_signal_add(&s->events.map, &v->map);
	v->unmap.notify = view_unmap;
	wl_signal_add(&s->events.unmap, &v->unmap);
	v->commit.notify = view_commit;
	wl_signal_add(&s->events.commit, &v->commit);
	v->destroy.notify = view_destroy;
	wl_signal_add(&toplevel->events.destroy, &v->destroy);
	v->request_move.notify = request_move;
	wl_signal_add(&toplevel->events.request_move, &v->request_move);
	v->request_resize.notify = request_resize;
	wl_signal_add(&toplevel->events.request_resize, &v->request_resize);
	v->request_maximize.notify = request_maximize;
	wl_signal_add(&toplevel->events.request_maximize, &v->request_maximize);
	v->request_fullscreen.notify = request_fullscreen;
	wl_signal_add(&toplevel->events.request_fullscreen, &v->request_fullscreen);
	v->request_minimize.notify = request_minimize;
	wl_signal_add(&toplevel->events.request_minimize, &v->request_minimize);
	v->set_title.notify = set_title;
	wl_signal_add(&toplevel->events.set_title, &v->set_title);
	v->set_app_id.notify = set_app_id;
	wl_signal_add(&toplevel->events.set_app_id, &v->set_app_id);

	struct view *parent = view_from_toplevel(toplevel->parent);
	emit(LUXCOMP_EV_VIEW_NEW, v->id, parent ? parent->id : 0, 0, 0);
}

/* ---- popupy ---- */

struct popup {
	struct wlr_xdg_popup *popup;
	struct wl_listener commit, map, unmap, destroy;
};

static void
popup_commit(struct wl_listener *listener, void *data)
{
	struct popup *p = wl_container_of(listener, p, commit);
	if (!p->popup->base->initial_commit) {
		return;
	}
	/* popup nesmi vyjet z vystupu (menu u okraje obrazovky). wlroots chce hranice v souradnicich
	 * korenoveho povrchu (okno nebo plocha layer-shell), ne rodice: u podnabidky by jinak byly posunute
	 * o polohu nadrazene nabidky a podnabidka by se zbytecne otocila na druhou stranu. */
	struct wlr_scene_tree *tree = p->popup->base->data, *root_tree = NULL;
	struct wlr_surface *root = p->popup->parent;
	struct wlr_xdg_surface *xdg;
	while ((xdg = root ? wlr_xdg_surface_try_from_wlr_surface(root) : NULL)
			&& xdg->role == WLR_XDG_SURFACE_ROLE_POPUP && xdg->popup) {
		root = xdg->popup->parent;
	}
	if (xdg) {
		root_tree = xdg->data;
	} else if (root) {
		struct wlr_layer_surface_v1 *ls = wlr_layer_surface_v1_try_from_wlr_surface(root);
		root_tree = ls ? ls->data : NULL;
	}
	int lx, ly, rx, ry;
	struct wlr_box box = { 0 };
	if (tree && root_tree && wlr_scene_node_coords(tree->node.parent ? &tree->node.parent->node
			: &tree->node, &lx, &ly) && wlr_scene_node_coords(&root_tree->node, &rx, &ry)) {
		/* vystup podle bodu ukotveni (polozka menu, tlacitko), ne podle rohu rodice: okno pres dva monitory
		 * otevre menu na tom, kde se kliklo. anchor_rect je vuci geometrii okna rodice. */
		struct wlr_box anchor = p->popup->scheduled.rules.anchor_rect;
		double ax = lx + anchor.x + anchor.width / 2.0, ay = ly + anchor.y + anchor.height / 2.0;
		struct wlr_xdg_surface *parent_xdg = p->popup->parent
			? wlr_xdg_surface_try_from_wlr_surface(p->popup->parent) : NULL;
		if (parent_xdg) {
			ax += parent_xdg->geometry.x;
			ay += parent_xdg->geometry.y;
		}
		struct output *o = output_at(ax, ay);
		if (!o) {
			/* kotva mimo monitory (okno castecne za okrajem): nejblizsi monitor */
			double cx, cy;
			wlr_output_layout_closest_point(comp.layout, NULL, ax, ay, &cx, &cy);
			o = output_at(cx, cy);
		}
		if (o) {
			wlr_output_layout_get_box(comp.layout, o->wlr_output, &box);
			box.x -= rx;
			box.y -= ry;
			wlr_xdg_popup_unconstrain_from_box(p->popup, &box);
		}
	}
	wlr_xdg_surface_schedule_configure(p->popup->base);
}

/* Nabidka s grabem (xdg_popup.grab, GTK menu) dostane klavesnici, i kdyz jeji rodic klavesnici nema
 * (lista je layer-shell bez klavesnice). Po zavreni se zamereni vrati rodicovske nabidce, exkluzivni
 * vrstve nebo zamerenemu oknu. */
static void
popup_map(struct wl_listener *listener, void *data)
{
	struct popup *p = wl_container_of(listener, p, map);
	if (p->popup->seat == comp.seat) {
		seat_enter_direct(p->popup->base->surface);
	}
}

static void
popup_release_focus(struct popup *p)
{
	struct wlr_surface *surface = p->popup->base->surface;
	if (comp.seat->keyboard_state.focused_surface != surface) {
		return;
	}
	struct wlr_xdg_popup *parent = p->popup->parent
		? wlr_xdg_popup_try_from_wlr_surface(p->popup->parent) : NULL;
	if (parent && parent->seat == comp.seat && parent->base->surface->mapped) {
		seat_enter_direct(parent->base->surface);
	} else if (comp.layer_focus) {
		seat_enter_direct(comp.layer_focus);
	} else {
		seat_enter_direct(comp.focused && comp.focused->mapped ? view_surface(comp.focused) : NULL);
	}
}

static void
popup_unmap(struct wl_listener *listener, void *data)
{
	struct popup *p = wl_container_of(listener, p, unmap);
	popup_release_focus(p);
}

static void
popup_destroy(struct wl_listener *listener, void *data)
{
	struct popup *p = wl_container_of(listener, p, destroy);
	popup_release_focus(p);
	wl_list_remove(&p->commit.link);
	wl_list_remove(&p->map.link);
	wl_list_remove(&p->unmap.link);
	wl_list_remove(&p->destroy.link);
	free(p);
}

void
popup_attach(struct wlr_xdg_popup *popup, struct wlr_scene_tree *parent_tree)
{
	if (!parent_tree || popup->base->data) {
		return;
	}
	popup->base->data = wlr_scene_xdg_surface_create(parent_tree, popup->base);

	struct popup *p = calloc(1, sizeof(*p));
	if (!p) {
		return;
	}
	p->popup = popup;
	p->commit.notify = popup_commit;
	wl_signal_add(&popup->base->surface->events.commit, &p->commit);
	p->map.notify = popup_map;
	wl_signal_add(&popup->base->surface->events.map, &p->map);
	p->unmap.notify = popup_unmap;
	wl_signal_add(&popup->base->surface->events.unmap, &p->unmap);
	p->destroy.notify = popup_destroy;
	wl_signal_add(&popup->events.destroy, &p->destroy);
}

/* Popup layer-shell (nabidka listy) prijde bez rodice; rodice mu da az zwlr_layer_surface_v1.get_popup
 * (layer_new_popup v core.c) */
static void
new_popup(struct wl_listener *listener, void *data)
{
	struct wlr_xdg_popup *popup = data;
	struct wlr_scene_tree *parent_tree = NULL;
	struct wlr_xdg_surface *xdg = popup->parent
		? wlr_xdg_surface_try_from_wlr_surface(popup->parent) : NULL;
	if (xdg) {
		parent_tree = xdg->data;
	} else if (popup->parent) {
		struct wlr_layer_surface_v1 *ls =
			wlr_layer_surface_v1_try_from_wlr_surface(popup->parent);
		parent_tree = ls ? ls->data : NULL;
	}
	popup_attach(popup, parent_tree);
}

/* ---- xdg-decoration: kdo kresli zahlavi ---- */

static void
deco_request_mode(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, deco_request_mode);
	bool server = v->xdg_deco->requested_mode
		!= WLR_XDG_TOPLEVEL_DECORATION_V1_MODE_CLIENT_SIDE;
	emit(LUXCOMP_EV_VIEW_REQUEST, v->id, LUXCOMP_REQ_DECORATION, server, 0);
	apply_decoration_mode(v);
}

static void
deco_destroy_handler(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, deco_destroy);
	wl_list_remove(&v->deco_request_mode.link);
	wl_list_remove(&v->deco_destroy.link);
	v->xdg_deco = NULL;
	emit(LUXCOMP_EV_VIEW_REQUEST, v->id, LUXCOMP_REQ_DECORATION, 0, LUXCOMP_ORIGIN_CLIENT);
}

/* org_kde_kwin_server_decoration: GTK 3 okna bez headerbaru (Thunar) chteji zahlavi od kompozitoru
 * pres tento protokol, xdg-decoration neznaji. xdg-decoration ma prednost. */
static void
kde_mode_request(struct wlr_server_decoration *d)
{
	struct view *v = d->surface ? view_from_surface(d->surface) : NULL;
	if (v && v->toplevel && !v->xdg_deco && view_surface(v) == d->surface) {
		emit(LUXCOMP_EV_VIEW_REQUEST, v->id, LUXCOMP_REQ_DECORATION,
			d->mode == WLR_SERVER_DECORATION_MANAGER_MODE_SERVER, 0);
	}
}

struct kde_deco {
	struct wlr_server_decoration *d;
	struct wl_listener mode, destroy;
};

static void
kde_mode(struct wl_listener *listener, void *data)
{
	struct kde_deco *k = wl_container_of(listener, k, mode);
	kde_mode_request(k->d);
}

static void
kde_destroy(struct wl_listener *listener, void *data)
{
	struct kde_deco *k = wl_container_of(listener, k, destroy);
	wl_list_remove(&k->mode.link);
	wl_list_remove(&k->destroy.link);
	free(k);
}

static void
new_kde_decoration(struct wl_listener *listener, void *data)
{
	struct kde_deco *k = calloc(1, sizeof(*k));
	if (!k) {
		return;
	}
	k->d = data;
	k->mode.notify = kde_mode;
	wl_signal_add(&k->d->events.mode, &k->mode);
	k->destroy.notify = kde_destroy;
	wl_signal_add(&k->d->events.destroy, &k->destroy);
	kde_mode_request(k->d);
}

static enum wl_iterator_result
find_kde_manager(struct wl_resource *resource, void *data)
{
	bool *found = data;
	*found = strcmp(wl_resource_get_class(resource), "org_kde_kwin_server_decoration_manager") == 0;
	return *found ? WL_ITERATOR_STOP : WL_ITERATOR_CONTINUE;
}

/* GTK asks for our title bar through the KDE protocol. A client that knows it and did not ask draws its own. */
static bool
client_knows_kde_decoration(struct wlr_surface *s)
{
	bool found = false;
	wl_client_for_each_resource(wl_resource_get_client(s->resource), find_kde_manager, &found);
	return found;
}

/* Dekorace KDE může vzniknout ještě před rolí okna, proto ji zkontrolujeme při mapování. */
static void
check_client_decoration(struct view *v, bool mapping)
{
	struct wlr_surface *s = v->toplevel ? view_surface(v) : NULL;
	struct wlr_server_decoration *d;
	if (!s || v->xdg_deco) {
		return;
	}
	struct wlr_box geometry = v->toplevel->base->geometry;
	/* No client draws a shadow around a maximized or full screen window, but Wine crops its frame there. */
	bool framed = v->toplevel->current.maximized || v->toplevel->current.fullscreen;
	bool client_shadow = !framed && geometry.x > 0 && geometry.y > 0
		&& geometry.width < s->current.width - geometry.x
		&& geometry.height < s->current.height - geometry.y;
	if (!mapping && !client_shadow) {
		return;
	}
	wl_list_for_each(d, &comp.kde_deco_mgr->decorations, link) {
		if (d->surface == s) {
			if (mapping) {
				kde_mode_request(d);
			}
			return;
		}
	}
	/* GTK 4 s vlastním záhlavím nemusí vyjednat dekorace. Geometrii okna odsazuje
	 * dovnitř povrchu kvůli vlastnímu stínu, takže další záhlaví nepřidáváme.
	 * A window opened maximized has no shadow. */
	if (client_shadow || client_knows_kde_decoration(s)) {
		emit(LUXCOMP_EV_VIEW_REQUEST, v->id, LUXCOMP_REQ_DECORATION, 0,
			LUXCOMP_ORIGIN_CLIENT);
	}
}

static void
new_decoration(struct wl_listener *listener, void *data)
{
	struct wlr_xdg_toplevel_decoration_v1 *d = data;
	struct view *v = view_from_toplevel(d->toplevel);
	if (!v) {
		return;
	}
	v->xdg_deco = d;
	v->deco_request_mode.notify = deco_request_mode;
	wl_signal_add(&d->events.request_mode, &v->deco_request_mode);
	v->deco_destroy.notify = deco_destroy_handler;
	wl_signal_add(&d->events.destroy, &v->deco_destroy);
	/* vychozi: zahlavi LuxOS kresli kompozitor, politika muze zmenit */
	luxcomp_view_set_decorated(v->id, 1);
}

void
views_init(void)
{
	comp.xdg_shell = wlr_xdg_shell_create(comp.display, 6);
	comp.new_toplevel.notify = new_toplevel;
	wl_signal_add(&comp.xdg_shell->events.new_toplevel, &comp.new_toplevel);
	comp.new_popup.notify = new_popup;
	wl_signal_add(&comp.xdg_shell->events.new_popup, &comp.new_popup);
	comp.kde_deco_mgr = wlr_server_decoration_manager_create(comp.display);
	wlr_server_decoration_manager_set_default_mode(comp.kde_deco_mgr,
		WLR_SERVER_DECORATION_MANAGER_MODE_SERVER);
	comp.new_kde_decoration.notify = new_kde_decoration;
	wl_signal_add(&comp.kde_deco_mgr->events.new_decoration, &comp.new_kde_decoration);
	comp.deco_mgr = wlr_xdg_decoration_manager_v1_create(comp.display);
	/* Dialog of another process (portal file chooser) attached to the window of the app */
	struct wlr_xdg_foreign_registry *foreign = wlr_xdg_foreign_registry_create(comp.display);
	if (foreign) {
		wlr_xdg_foreign_v1_create(comp.display, foreign);
		wlr_xdg_foreign_v2_create(comp.display, foreign);
	}
	comp.new_decoration.notify = new_decoration;
	wl_signal_add(&comp.deco_mgr->events.new_toplevel_decoration, &comp.new_decoration);
}

bool
view_fullscreen(struct view *v)
{
#if WLR_HAS_XWAYLAND
	if (v->xsurface) {
		return v->xsurface->fullscreen;
	}
#endif
	return v->toplevel && v->toplevel->pending.fullscreen;
}

int
view_deco_top(struct view *v)
{
	/* The state we asked for, not the one the client has confirmed: Photoshop leaves full screen and asks to be
	 * maximized at once, and the title bar would end up under the panel. */
	bool fullscreen = v->toplevel ? v->toplevel->scheduled.fullscreen : view_fullscreen(v);
	return v->decorated && v->deco && !fullscreen ? deco_height(v->deco) : 0;
}

/* ---- API ---- */

static int64_t
xview_get(struct view *v, int64_t prop)
{
#if WLR_HAS_XWAYLAND
	struct wlr_xwayland_surface *xs = v->xsurface;
	xcb_size_hints_t *h = xs->size_hints;
	switch (prop) {
	case LUXCOMP_VIEW_MAXIMIZED: return xs->maximized_horz && xs->maximized_vert;
	case LUXCOMP_VIEW_PARENT: return xs->parent && xs->parent->data
		? ((struct view *)xs->parent->data)->id : 0;
	case LUXCOMP_VIEW_MIN_W: return h ? h->min_width : 0;
	case LUXCOMP_VIEW_MIN_H: return h ? h->min_height : 0;
	case LUXCOMP_VIEW_MAX_W: return h && h->max_width > 0 ? h->max_width : 0;
	case LUXCOMP_VIEW_MAX_H: return h && h->max_height > 0 ? h->max_height : 0;
	case LUXCOMP_VIEW_PID: return xs->pid;
	}
#endif
	return 0;
}

int64_t
luxcomp_view_get(int64_t id, int64_t prop)
{
	struct view *v = view_by_id(id);
	if (!v) {
		return 0;
	}
	int w = view_width(v), h = view_height(v);
	switch (prop) {
	case LUXCOMP_VIEW_X: return v->x;
	case LUXCOMP_VIEW_Y: return v->y;
	case LUXCOMP_VIEW_W: return w;
	case LUXCOMP_VIEW_H: return h;
	case LUXCOMP_VIEW_DECO_TOP: return view_deco_top(v);
	case LUXCOMP_VIEW_FULLSCREEN: return view_fullscreen(v);
	case LUXCOMP_VIEW_OUTPUT: {
		struct output *o = output_at(v->x + w / 2, v->y + h / 2);
		return o ? o->id : 0;
	}
	case LUXCOMP_VIEW_WORKSPACE: return v->workspace->id;
	case LUXCOMP_VIEW_MAPPED: return v->mapped;
	case LUXCOMP_VIEW_VISIBLE: return v->visible;
	case LUXCOMP_VIEW_FOCUSED: return comp.focused == v;
	case LUXCOMP_VIEW_LAYER: return v->layer;
	case LUXCOMP_VIEW_X11: return v->xsurface != NULL;
	case LUXCOMP_VIEW_SANDBOXED: return view_sandbox(v) != NULL;
	case LUXCOMP_VIEW_CONTENT_TYPE: return gaming_content_type(view_surface(v));
	case LUXCOMP_VIEW_TEARING: return gaming_tearing_hint(view_surface(v));
	}
	if (v->xsurface) {
		return xview_get(v, prop);
	}
	struct wlr_xdg_toplevel *t = v->toplevel;
	switch (prop) {
	case LUXCOMP_VIEW_PARENT: {
		struct view *p = view_from_toplevel(t->parent);
		return p ? p->id : 0;
	}
	case LUXCOMP_VIEW_MAXIMIZED: return t->pending.maximized;
	case LUXCOMP_VIEW_REQUESTED_FULLSCREEN_OUTPUT: {
		struct wlr_output *wo = t->requested.fullscreen_output;
		struct output *o = wo && wo->enabled ? wo->data : NULL;
		return o ? o->id : 0;
	}
	case LUXCOMP_VIEW_MIN_W: return t->current.min_width;
	case LUXCOMP_VIEW_MIN_H: return t->current.min_height;
	case LUXCOMP_VIEW_MAX_W: return t->current.max_width;
	case LUXCOMP_VIEW_MAX_H: return t->current.max_height;
	case LUXCOMP_VIEW_PID: {
		pid_t pid = 0;
		wl_client_get_credentials(t->base->client->client, &pid, NULL, NULL);
		return pid;
	}
	}
	return 0;
}

/* Metadata soketu wp-security-context, pres ktery se klient pripojil. X11 okna jdou pres XWayland
 * kompozitoru (mimo sandbox); aplikace v sandboxu ma vlastni Xwayland jako klienta Waylandu. */
static const struct wlr_security_context_v1_state *
view_sandbox(struct view *v)
{
	if (!v || !v->toplevel) {
		return NULL;
	}
	return wlr_security_context_manager_v1_lookup_client(comp.security, v->toplevel->base->client->client);
}

const char *
luxcomp_view_sandbox_engine(int64_t id)
{
	const struct wlr_security_context_v1_state *s = view_sandbox(view_by_id(id));
	return s && s->sandbox_engine ? s->sandbox_engine : "";
}

const char *
luxcomp_view_sandbox_app_id(int64_t id)
{
	const struct wlr_security_context_v1_state *s = view_sandbox(view_by_id(id));
	return s && s->app_id ? s->app_id : "";
}

const char *
luxcomp_view_sandbox_instance(int64_t id)
{
	const struct wlr_security_context_v1_state *s = view_sandbox(view_by_id(id));
	return s && s->instance_id ? s->instance_id : "";
}

void
luxcomp_view_set_compact(int64_t id, int64_t on)
{
	struct view *v = view_by_id(id);
	if (!v || v->compact == !!on) {
		return;
	}
	v->compact = on;
	if (v->deco) {
		deco_redraw(v->deco);
	}
}

void
luxcomp_view_set_badge(int64_t id, const char *text)
{
	struct view *v = view_by_id(id);
	if (!v) {
		return;
	}
	if (!text || !*text) {
		text = NULL;
	}
	if ((!text && !v->badge) || (text && v->badge && !strcmp(text, v->badge))) {
		return;
	}
	free(v->badge);
	v->badge = text ? strdup(text) : NULL;
	if (v->deco) {
		deco_redraw(v->deco);
	}
}

static void
set_override(char **slot, const char *text)
{
	free(*slot);
	*slot = text && *text ? strdup(text) : NULL;
}

void
luxcomp_view_set_names(int64_t id, const char *app_id, const char *title)
{
	struct view *v = view_by_id(id);
	if (!v) {
		return;
	}
	set_override(&v->app_id_override, app_id);
	set_override(&v->title_override, title);
	if (v->deco) {
		deco_update(v->deco);
	}
	if (v->mapped) {
		foreign_update(v);
	}
}

/* X11: app_id = WM_CLASS (trida), jako u labwc a xfwm4 */
const char *
luxcomp_view_app_id(int64_t id)
{
	struct view *v = view_by_id(id);
	if (v && v->app_id_override) {
		return v->app_id_override;
	}
#if WLR_HAS_XWAYLAND
	if (v && v->xsurface) {
		return v->xsurface->class;
	}
#endif
	return v ? v->toplevel->app_id : NULL;
}

const char *
luxcomp_view_title(int64_t id)
{
	struct view *v = view_by_id(id);
	if (v && v->title_override) {
		return v->title_override;
	}
#if WLR_HAS_XWAYLAND
	if (v && v->xsurface) {
		return v->xsurface->title;
	}
#endif
	return v ? v->toplevel->title : NULL;
}

int64_t
luxcomp_view_next(int64_t id)
{
	struct wl_list *pos = &comp.views_list;
	if (id) {
		struct view *v = view_by_id(id);
		if (!v) {
			return 0;
		}
		pos = &v->link;
	}
	for (pos = pos->next; pos != &comp.views_list; pos = pos->next) {
		struct view *v = wl_container_of(pos, v, link);
		if (v->mapped) {
			return v->id;
		}
	}
	return 0;
}

void
luxcomp_view_move(int64_t id, int64_t x, int64_t y)
{
	struct view *v = view_by_id(id);
	if (!v) {
		return;
	}
	gaming_view_moved(v, x - v->x, y - v->y);
	v->x = x;
	v->y = y;
	wlr_scene_node_set_position(&v->tree->node, x, y);
	if (v->deco) {
		deco_moved(v->deco);
	}
	if (v->xsurface) {
		/* X klient musi znat svou polohu (menu, souradnice ukazatele) */
		wlr_xwayland_surface_configure(v->xsurface, x, y, view_width(v), view_height(v));
	}
	foreign_update(v);
}

void
luxcomp_view_resize(int64_t id, int64_t w, int64_t h)
{
	struct view *v = view_by_id(id);
	if (v && v->xsurface) {
		wlr_xwayland_surface_configure(v->xsurface, v->x, v->y, w, h);
	} else if (v && v->toplevel->base->initialized) {
		wlr_xdg_toplevel_set_size(v->toplevel, w, h);
	}
}

static void
set_activated(struct view *v, bool on)
{
	if (v->xsurface) {
		wlr_xwayland_surface_activate(v->xsurface, on);
	} else {
		wlr_xdg_toplevel_set_activated(v->toplevel, on);
	}
	if (v->deco) {
		deco_update(v->deco);
	}
	foreign_update(v);
}

void
luxcomp_view_focus(int64_t id)
{
	struct view *v = view_by_id(id);
	if (v && !v->mapped) {
		return;
	}
	struct view *prev = comp.focused;
	comp.focused = v;
	if (prev && prev != v) {
		set_activated(prev, false);
	}
	if (v) {
		set_activated(v, true);
	}
	/* exkluzivni vrstva (zamek, spoustec) si klavesnici drzi; vrstva na pozadani ji okno vrati, jakmile
	 * politika nejake zameri (nove okno, Alt+Tab, Dock) */
	if (v && comp.layer_focus && layer_on_demand(comp.layer_focus)) {
		comp.layer_focus = NULL;
	}
	if (!comp.layer_focus) {
		seat_focus_surface(v ? view_surface(v) : NULL);
	}
}

void
luxcomp_view_raise(int64_t id)
{
	struct view *v = view_by_id(id);
	if (v) {
		wlr_scene_node_raise_to_top(&v->tree->node);
		wl_list_remove(&v->link);
		wl_list_insert(&comp.views_list, &v->link);
		xwayland_restack();
	}
}

void
luxcomp_view_set_state(int64_t id, int64_t state, int64_t on)
{
	struct view *v = view_by_id(id);
	if (!v || (v->toplevel && !v->toplevel->base->initialized)) {
		return;
	}
	if (v->xsurface) {
		if (state == LUXCOMP_STATE_FULLSCREEN) {
			wlr_xwayland_surface_set_fullscreen(v->xsurface, on);
		} else if (state == LUXCOMP_STATE_MAXIMIZED) {
			wlr_xwayland_surface_set_maximized(v->xsurface, on, on);
		}
	} else if (state == LUXCOMP_STATE_FULLSCREEN) {
		wlr_xdg_toplevel_set_fullscreen(v->toplevel, on);
	} else if (state == LUXCOMP_STATE_MAXIMIZED) {
		wlr_xdg_toplevel_set_maximized(v->toplevel, on);
	} else if (state == LUXCOMP_STATE_TILED) {
		wlr_xdg_toplevel_set_tiled(v->toplevel, on ? WLR_EDGE_TOP | WLR_EDGE_BOTTOM
			| WLR_EDGE_LEFT | WLR_EDGE_RIGHT : WLR_EDGE_NONE);
	}
	if (v->deco) {
		deco_update(v->deco);
	}
	foreign_update(v);
}

void
luxcomp_view_set_layer(int64_t id, int64_t layer)
{
	struct view *v = view_by_id(id);
	if (v && layer >= LUXCOMP_LAYER_NORMAL && layer <= LUXCOMP_LAYER_FULLSCREEN) {
		v->layer = layer;
		wlr_scene_node_reparent(&v->tree->node, parent_tree(v));
		view_update_enabled(v);
		xwayland_restack();
	}
}

void
luxcomp_view_set_workspace(int64_t id, int64_t ws_id)
{
	struct view *v = view_by_id(id);
	struct workspace *ws = workspace_by_id(ws_id);
	if (v && ws) {
		v->workspace = ws;
		wlr_scene_node_reparent(&v->tree->node, parent_tree(v));
		view_update_enabled(v);
	}
}

void
luxcomp_view_set_decorated(int64_t id, int64_t on)
{
	struct view *v = view_by_id(id);
	if (!v) {
		return;
	}
	v->decorated = on;
	if (!v->deco) {
		v->deco = deco_create(v);
	} else {
		deco_set_ssd(v->deco, on);
	}
	if (v->toplevel) {
		apply_decoration_mode(v);
	}
}

void
luxcomp_view_set_visible(int64_t id, int64_t on)
{
	struct view *v = view_by_id(id);
	if (!v) {
		return;
	}
	v->visible = on;
	view_update_enabled(v);
	if (!on && comp.focused == v) {
		luxcomp_view_focus(0);
	}
	if (v->xsurface && v->mapped) {
		wlr_xwayland_surface_set_minimized(v->xsurface, !on);
	}
	foreign_update(v);
}

void
luxcomp_view_close(int64_t id)
{
	struct view *v = view_by_id(id);
	if (v && v->xsurface) {
		wlr_xwayland_surface_close(v->xsurface);
	} else if (v) {
		wlr_xdg_toplevel_send_close(v->toplevel);
	}
}
