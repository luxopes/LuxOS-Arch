/*
 * Okna pro shell: wlr-foreign-toplevel-management (Dock: aktivace, minimalizace, obnoveni,
 * maximalizace, cela obrazovka, zavreni), ext-foreign-toplevel-list a snimek jednoho okna
 * (ext-foreign-toplevel-image-capture-source, vlastni scena okna). Pozadavky z Docku jdou politice jako
 * VIEW_REQUEST s puvodem LUXCOMP_ORIGIN_TASKBAR, rozhoduje ona.
 */
#define _GNU_SOURCE
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/pidfd.h>
#include <sys/socket.h>
#include <unistd.h>
#include <wlr/config.h>
#include <wlr/render/allocator.h>
#include <wlr/types/wlr_ext_foreign_toplevel_list_v1.h>
#include <wlr/types/wlr_ext_image_capture_source_v1.h>
#include <wlr/types/wlr_foreign_toplevel_management_v1.h>
#include <wlr/types/wlr_layer_shell_v1.h>
#include <wlr/types/wlr_output.h>
#include <wlr/types/wlr_scene.h>
#include <wlr/types/wlr_xdg_shell.h>
#if WLR_HAS_XWAYLAND
#include <wlr/xwayland/xwayland.h>
#endif
#include "internal.h"

struct close_watch {
	struct view *view;
	struct wl_event_source *timer;
	struct wl_listener x_timeout;
	uint32_t serial;
	int pidfd;
};

static void
close_watch_clear(struct view *v)
{
	struct close_watch *watch = v->close_watch;
	if (!watch) {
		return;
	}
	v->close_watch = NULL;
	if (watch->timer) {
		wl_event_source_remove(watch->timer);
	}
	if (watch->pidfd >= 0) {
		close(watch->pidfd);
	}
	wl_list_remove(&watch->x_timeout.link);
	free(watch);
}

static int
close_check(void *data)
{
	struct close_watch *watch = data;
	struct view *v = watch->view;
	if (v->toplevel && watch->serial != 0 && v->toplevel->base->client->ping_serial == watch->serial) {
		/* skoro 10 s bez odpovedi na ping: zamrzla aplikace, ne jen chvili zaneprazdnena.
		 * PID prevzal kernel z Wayland spojeni, pidfd chrani proti opetovnemu pouziti PID. */
		pidfd_send_signal(watch->pidfd, SIGKILL, NULL, 0);
	}
	close_watch_clear(v);
	return 0;
}

/* The kernel reports the PID of the Wayland connection; the pidfd stays valid when the PID is reused. */
static int
client_pidfd(struct wl_client *client)
{
	pid_t pid;
	uid_t uid;
	int pidfd = -1;
	socklen_t size = sizeof(pidfd);
	wl_client_get_credentials(client, &pid, &uid, NULL);
	if (uid != geteuid() || pid <= 1 || pid == getpid()
			|| getsockopt(wl_client_get_fd(client), SOL_SOCKET, SO_PEERPIDFD, &pidfd, &size) < 0) {
		return -1;
	}
	return pidfd;
}

#if WLR_HAS_XWAYLAND
/* X11 PID může pocházet z vlastnosti nastavené klientem. Ukončíme přímo jeho X11 spojení. */
static void
kill_x_client(struct view *v)
{
	xcb_connection_t *connection = xcb_connect(comp.xwayland->display_name, NULL);
	if (!xcb_connection_has_error(connection)) {
		xcb_kill_client(connection, v->xsurface->window_id);
		xcb_flush(connection);
	}
	xcb_disconnect(connection);
}

static void
close_xwayland_timeout(struct wl_listener *listener, void *data)
{
	struct close_watch *watch = wl_container_of(listener, watch, x_timeout);
	struct view *v = watch->view;
	kill_x_client(v);
	close_watch_clear(v);
}
#endif

static void
watch_taskbar_close(struct view *v)
{
	if (v->close_watch) {
		return;
	}
	struct close_watch *watch = calloc(1, sizeof(*watch));
	if (!watch) {
		return;
	}
	watch->view = v;
	watch->pidfd = -1;
	wl_list_init(&watch->x_timeout.link);
	v->close_watch = watch;
	watch->timer = wl_event_loop_add_timer(wl_display_get_event_loop(comp.display), close_check, watch);
	if (!watch->timer) {
		close_watch_clear(v);
		return;
	}
#if WLR_HAS_XWAYLAND
	if (v->xsurface) {
		if (!v->xsurface->pinging) {
			wlr_xwayland_surface_ping(v->xsurface);
			if (v->xsurface->pinging && wl_event_source_timer_update(watch->timer, 12000) == 0) {
				watch->x_timeout.notify = close_xwayland_timeout;
				wl_signal_add(&v->xsurface->events.ping_timeout, &watch->x_timeout);
				return;
			}
		}
		close_watch_clear(v);
		return;
	}
#endif
	struct wlr_xdg_surface *surface = v->toplevel->base;
	if (surface->client->ping_serial == 0) {
		watch->pidfd = client_pidfd(surface->client->client);
	}
	if (watch->pidfd < 0) {
		close_watch_clear(v);
		return;
	}
	wlr_xdg_surface_ping(surface);
	watch->serial = surface->client->ping_serial;
	/* wlroots po ping_timeout (vychozi 10 s) serial vynuluje: zkontrolovat chvili pred tim */
	int delay = comp.xdg_shell->ping_timeout - 1000;
	if (!watch->serial || delay <= 0 || wl_event_source_timer_update(watch->timer, delay) < 0) {
		close_watch_clear(v);
	}
}

static void
ftl_activate(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, ftl_activate);
	emit(LUXCOMP_EV_VIEW_REQUEST, v->id, LUXCOMP_REQ_ACTIVATE, LUXCOMP_ORIGIN_TASKBAR, 0);
}

static void
ftl_minimize(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, ftl_minimize);
	struct wlr_foreign_toplevel_handle_v1_minimized_event *e = data;
	emit(LUXCOMP_EV_VIEW_REQUEST, v->id, LUXCOMP_REQ_MINIMIZE, e->minimized,
		LUXCOMP_ORIGIN_TASKBAR);
}

static void
ftl_maximize(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, ftl_maximize);
	struct wlr_foreign_toplevel_handle_v1_maximized_event *e = data;
	emit(LUXCOMP_EV_VIEW_REQUEST, v->id, LUXCOMP_REQ_MAXIMIZE, e->maximized,
		LUXCOMP_ORIGIN_TASKBAR);
}

static void
ftl_fullscreen(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, ftl_fullscreen);
	struct wlr_foreign_toplevel_handle_v1_fullscreen_event *e = data;
	emit(LUXCOMP_EV_VIEW_REQUEST, v->id, LUXCOMP_REQ_FULLSCREEN, e->fullscreen,
		LUXCOMP_ORIGIN_TASKBAR);
}

static void
ftl_close(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, ftl_close);
	emit(LUXCOMP_EV_VIEW_REQUEST, v->id, LUXCOMP_REQ_CLOSE, 0, LUXCOMP_ORIGIN_TASKBAR);
}

/* Only the Dock that owns the foreign-toplevel object can name the window, never on the lock screen. */
static struct view *
dock_view(int64_t dock_pid, int64_t object_id)
{
	if (comp.locked || dock_pid <= 0 || object_id <= 0 || object_id > UINT32_MAX) {
		return NULL;
	}
	struct view *v;
	wl_list_for_each(v, &comp.views_list, link) {
		if (!v->ftl) {
			continue;
		}
		struct wl_resource *resource;
		wl_resource_for_each(resource, &v->ftl->resources) {
			if (wl_resource_get_id(resource) != object_id) {
				continue;
			}
			pid_t pid;
			wl_client_get_credentials(wl_resource_get_client(resource), &pid, NULL, NULL);
			if (pid == dock_pid) {
				return v;
			}
		}
	}
	return NULL;
}

void
luxcomp_dock_watch_close(int64_t dock_pid, int64_t object_id)
{
	struct view *v = dock_view(dock_pid, object_id);
	if (v) {
		watch_taskbar_close(v);
	}
}

int64_t
luxcomp_dock_view(int64_t dock_pid, int64_t object_id)
{
	struct view *v = dock_view(dock_pid, object_id);
	return v ? v->id : 0;
}

void
luxcomp_view_kill(int64_t id)
{
	struct view *v = view_by_id(id);
	if (!v) {
		return;
	}
#if WLR_HAS_XWAYLAND
	if (v->xsurface) {
		kill_x_client(v);
		return;
	}
#endif
	int pidfd = client_pidfd(v->toplevel->base->client->client);
	if (pidfd >= 0) {
		pidfd_send_signal(pidfd, SIGKILL, NULL, 0);
		close(pidfd);
	}
}

/* Ikona okna v Docku: cil animace minimalizace */
static void
ftl_rectangle(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, ftl_rectangle);
	struct wlr_foreign_toplevel_handle_v1_set_rectangle_event *e = data;
	struct wlr_layer_surface_v1 *ls = e->surface
		? wlr_layer_surface_v1_try_from_wlr_surface(e->surface) : NULL;
	struct wlr_scene_tree *tree = ls ? ls->data : NULL;
	int lx, ly;
	if (!tree || e->width <= 0 || e->height <= 0 || !wlr_scene_node_coords(&tree->node, &lx, &ly)) {
		v->icon_box = (struct wlr_box){ 0 };
		return;
	}
	v->icon_box = (struct wlr_box){ lx + e->x, ly + e->y, e->width, e->height };
}

void
foreign_map(struct view *v)
{
	const char *title = luxcomp_view_title(v->id), *app_id = luxcomp_view_app_id(v->id);
	struct wlr_ext_foreign_toplevel_handle_v1_state state = {
		.title = title ? title : "", .app_id = app_id ? app_id : "",
	};
	v->ext = wlr_ext_foreign_toplevel_handle_v1_create(comp.ext_list, &state);
	if (v->ext) {
		v->ext->data = v;
	}
	v->ftl = wlr_foreign_toplevel_handle_v1_create(comp.ftl_mgr);
	if (!v->ftl) {
		return;
	}
	v->ftl->data = v;
	v->ftl_activate.notify = ftl_activate;
	wl_signal_add(&v->ftl->events.request_activate, &v->ftl_activate);
	v->ftl_minimize.notify = ftl_minimize;
	wl_signal_add(&v->ftl->events.request_minimize, &v->ftl_minimize);
	v->ftl_maximize.notify = ftl_maximize;
	wl_signal_add(&v->ftl->events.request_maximize, &v->ftl_maximize);
	v->ftl_fullscreen.notify = ftl_fullscreen;
	wl_signal_add(&v->ftl->events.request_fullscreen, &v->ftl_fullscreen);
	v->ftl_close.notify = ftl_close;
	wl_signal_add(&v->ftl->events.request_close, &v->ftl_close);
	v->ftl_rectangle.notify = ftl_rectangle;
	wl_signal_add(&v->ftl->events.set_rectangle, &v->ftl_rectangle);
	struct view *parent = view_by_id(luxcomp_view_get(v->id, LUXCOMP_VIEW_PARENT));
	if (parent && parent->ftl) {
		wlr_foreign_toplevel_handle_v1_set_parent(v->ftl, parent->ftl);
	}
	foreign_update(v);
}

static void
end_capture(struct view *v)
{
	if (v->capture_scene) {
		wlr_scene_node_destroy(&v->capture_scene->tree.node);
		v->capture_scene = NULL;
		v->capture_tree = NULL;
	}
}

void
foreign_stop_captures(void)
{
	struct view *v;
	wl_list_for_each(v, &comp.views_list, link) {
		end_capture(v);
	}
}

void
foreign_unmap(struct view *v)
{
	close_watch_clear(v);
	if (v->ftl) {
		wl_list_remove(&v->ftl_activate.link);
		wl_list_remove(&v->ftl_minimize.link);
		wl_list_remove(&v->ftl_maximize.link);
		wl_list_remove(&v->ftl_fullscreen.link);
		wl_list_remove(&v->ftl_close.link);
		wl_list_remove(&v->ftl_rectangle.link);
		/* deti ukazuji na rodice; handle rodice by jinak visel */
		struct view *c;
		wl_list_for_each(c, &comp.views_list, link) {
			if (c->ftl && c->ftl->parent == v->ftl) {
				wlr_foreign_toplevel_handle_v1_set_parent(c->ftl, NULL);
			}
		}
		wlr_foreign_toplevel_handle_v1_destroy(v->ftl);
		v->ftl = NULL;
		v->ftl_output = NULL;
	}
	if (v->ext) {
		wlr_ext_foreign_toplevel_handle_v1_destroy(v->ext);
		v->ext = NULL;
	}
	/* zanikne i zdroj snimku (posloucha zanik korene sceny) */
	end_capture(v);
}

void
foreign_update(struct view *v)
{
	if (!v->ftl) {
		return;
	}
	const char *title = luxcomp_view_title(v->id), *app_id = luxcomp_view_app_id(v->id);
	title = title ? title : "";
	app_id = app_id ? app_id : "";
	/* knihovna posila udalost jen pri zmene */
	wlr_foreign_toplevel_handle_v1_set_title(v->ftl, title);
	wlr_foreign_toplevel_handle_v1_set_app_id(v->ftl, app_id);
	wlr_foreign_toplevel_handle_v1_set_activated(v->ftl, comp.focused == v);
	wlr_foreign_toplevel_handle_v1_set_minimized(v->ftl, !v->visible);
	wlr_foreign_toplevel_handle_v1_set_maximized(v->ftl,
		luxcomp_view_get(v->id, LUXCOMP_VIEW_MAXIMIZED));
	wlr_foreign_toplevel_handle_v1_set_fullscreen(v->ftl,
		luxcomp_view_get(v->id, LUXCOMP_VIEW_FULLSCREEN));
	struct output *o = output_by_id(luxcomp_view_get(v->id, LUXCOMP_VIEW_OUTPUT));
	struct wlr_output *wo = o ? o->wlr_output : NULL;
	if (wo != v->ftl_output) {
		if (v->ftl_output) {
			wlr_foreign_toplevel_handle_v1_output_leave(v->ftl, v->ftl_output);
		}
		if (wo) {
			wlr_foreign_toplevel_handle_v1_output_enter(v->ftl, wo);
		}
		v->ftl_output = wo;
	}
	if (v->ext && (strcmp(v->ext->title ? v->ext->title : "", title)
			|| strcmp(v->ext->app_id ? v->ext->app_id : "", app_id))) {
		struct wlr_ext_foreign_toplevel_handle_v1_state state = {
			.title = title, .app_id = app_id,
		};
		wlr_ext_foreign_toplevel_handle_v1_update_state(v->ext, &state);
	}
}

/* ---- snimek okna ---- */

static void
capture_destroy(struct wl_listener *listener, void *data)
{
	struct view *v = wl_container_of(listener, v, capture_destroy);
	wl_list_remove(&v->capture_destroy.link);
	v->capture = NULL;
}

/* Skryte uzly (podpovrch mimo orez nebo bez bufferu) presune na zacatek geometrie: wlroots je do velikosti
 * snimku pocita i vypnute, a skryty pomocny podpovrch Firefoxu na -198,-198 tak snimek roztahl o cerny pruh
 * vlevo a nahore. Jakmile podpovrch zasahne do orezu, wlroots mu polohu nastavi samo. */
static void
capture_park_hidden(struct wlr_scene_tree *tree, int x, int y, const struct wlr_box *g)
{
	struct wlr_scene_node *n;
	wl_list_for_each(n, &tree->children, link) {
		if (n->type == WLR_SCENE_NODE_TREE) {
			capture_park_hidden(wlr_scene_tree_from_node(n), x + n->x, y + n->y, g);
		} else if (n->type == WLR_SCENE_NODE_BUFFER && !n->enabled) {
			wlr_scene_node_set_position(n, g->x - x, g->y - y);
			wlr_scene_buffer_set_dest_size(wlr_scene_buffer_from_node(n), 1, 1);
		}
	}
}

/* Obsah okna bez stinu vlastniho zahlavi (CSD): orez na geometrii okna, meni se s kazdym commitem */
void
foreign_capture_clip(struct view *v)
{
	if (v->capture_tree && v->toplevel) {
		struct wlr_box *g = &v->toplevel->base->geometry;
		wlr_scene_subsurface_tree_set_clip(&v->capture_tree->node, g);
		capture_park_hidden(v->capture_tree, v->capture_tree->node.x, v->capture_tree->node.y, g);
	}
}

static void
toplevel_capture(struct wl_listener *listener, void *data)
{
	struct wlr_ext_foreign_toplevel_image_capture_source_manager_v1_request *req = data;
	if (comp.locked) {
		wlr_ext_foreign_toplevel_image_capture_source_manager_v1_request_accept(req, NULL);
		return;
	}
	struct view *v = req->toplevel_handle->data;
	/* Zdroj nad uzlem hlavni sceny by wlroots vykreslil jako celou scenu v obdelniku okna, i s okny a panely,
	 * ktere ho prekryvaji (sdileni jednoho okna by ukazalo i cizi obsah). Proto vlastni scena jen s povrchy
	 * okna (podpovrchy, bez zahlavi a stinu), jedna na okno, dokud je namapovane. */
	if (v && !v->capture && v->surface_tree && view_surface(v)) {
		v->capture_scene = wlr_scene_create();
		v->capture_tree = wlr_scene_subsurface_tree_create(&v->capture_scene->tree, view_surface(v));
		if (v->capture_tree) {
			tree_track(&v->capture_tree);
			foreign_capture_clip(v);
			v->capture = wlr_ext_image_capture_source_v1_create_with_scene_node(
				&v->capture_scene->tree.node, comp.loop, comp.allocator, comp.renderer);
		}
		if (!v->capture) {
			wlr_scene_node_destroy(&v->capture_scene->tree.node);
			v->capture_scene = NULL;
			v->capture_tree = NULL;
		}
		if (v->capture) {
			v->capture_destroy.notify = capture_destroy;
			wl_signal_add(&v->capture->events.destroy, &v->capture_destroy);
		}
	}
	/* bez zdroje dostane klient neplatny (inert) objekt, nikdy nevisi */
	wlr_ext_foreign_toplevel_image_capture_source_manager_v1_request_accept(req,
		v ? v->capture : NULL);
}

const char *
luxcomp_view_capture_id(int64_t id)
{
	struct view *v = view_by_id(id);
	return v && v->ext && v->ext->identifier ? v->ext->identifier : "";
}

void
foreign_init(void)
{
	comp.ftl_mgr = wlr_foreign_toplevel_manager_v1_create(comp.display);
	comp.ext_list = wlr_ext_foreign_toplevel_list_v1_create(comp.display, 1);
	struct wlr_ext_foreign_toplevel_image_capture_source_manager_v1 *capture =
		wlr_ext_foreign_toplevel_image_capture_source_manager_v1_create(comp.display, 1);
	comp.toplevel_capture.notify = toplevel_capture;
	wl_signal_add(&capture->events.new_request, &comp.toplevel_capture);
	security_mark(comp.ftl_mgr->global, LUXCOMP_WINDOWS);
	security_mark(comp.ext_list->global, LUXCOMP_WINDOWS);
	security_mark(capture->global, LUXCOMP_CAPTURE);
}
