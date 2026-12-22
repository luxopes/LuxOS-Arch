#define _GNU_SOURCE
#include <errno.h>
#include <poll.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>
#include <sys/eventfd.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <time.h>
#include <unistd.h>
#include "decoder.h"
#include "luxos-video.h"
#include "viewporter.h"

#define BUFFERS 3
#define SECOND 1000000000LL
#define THREAD_NICE 10

struct buffer {
	struct wl_buffer *wl;
	uint8_t *pixels;
	bool busy;
};

/* The video on one monitor. */
struct target {
	struct target *next;
	struct lvid_player *player;
	struct wl_surface *desktop;
	int width;
	int height;
	struct wl_surface *surface;
	struct wl_subsurface *subsurface;
	struct wp_viewport *viewport;
	struct wl_callback *callback;
};

struct lvid_player {
	struct wl_display *display;
	struct wl_display *wrapper;
	struct wl_event_queue *queue;
	struct wl_registry *registry;
	struct wl_compositor *compositor;
	struct wl_subcompositor *subcompositor;
	struct wl_shm *shm;
	struct wp_viewporter *viewporter;

	struct decoder *decoder;
	int width;
	int height;
	struct buffer buffers[BUFFERS];
	uint8_t *memory;
	size_t memory_size;

	pthread_t thread;
	bool thread_started;
	int wake_fd;

	/* the lock guards everything below and the dispatching of the event queue */
	pthread_mutex_t lock;
	struct target *targets;
	struct buffer *last;
	bool playing;
	bool stopping;
	int state;
	int frames;
};

static int64_t
now_ns(void)
{
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec * SECOND + t.tv_nsec;
}

static void
wake(struct lvid_player *p)
{
	uint64_t one = 1;
	if (write(p->wake_fd, &one, sizeof one) < 0) {
		/* the counter is full, so the thread wakes up anyway */
		return;
	}
}

/* ---- Wayland objects ---- */

static void
on_global(void *data, struct wl_registry *registry, uint32_t name, const char *interface, uint32_t version)
{
	(void)version;
	struct lvid_player *p = data;
	if (!strcmp(interface, wl_compositor_interface.name)) {
		p->compositor = wl_registry_bind(registry, name, &wl_compositor_interface, 4);
	} else if (!strcmp(interface, wl_subcompositor_interface.name)) {
		p->subcompositor = wl_registry_bind(registry, name, &wl_subcompositor_interface, 1);
	} else if (!strcmp(interface, wl_shm_interface.name)) {
		p->shm = wl_registry_bind(registry, name, &wl_shm_interface, 1);
	} else if (!strcmp(interface, wp_viewporter_interface.name)) {
		p->viewporter = wl_registry_bind(registry, name, &wp_viewporter_interface, 1);
	}
}

static void
on_global_remove(void *data, struct wl_registry *registry, uint32_t name)
{
	(void)data;
	(void)registry;
	(void)name;
}

static const struct wl_registry_listener registry_listener = { on_global, on_global_remove };

static bool
bind_globals(struct lvid_player *p)
{
	p->queue = wl_display_create_queue(p->display);
	p->wrapper = wl_proxy_create_wrapper(p->display);
	if (!p->queue || !p->wrapper) {
		return false;
	}
	wl_proxy_set_queue((struct wl_proxy *)p->wrapper, p->queue);
	p->registry = wl_display_get_registry(p->wrapper);
	wl_registry_add_listener(p->registry, &registry_listener, p);
	if (wl_display_roundtrip_queue(p->display, p->queue) < 0) {
		return false;
	}
	return p->compositor && p->subcompositor && p->shm && p->viewporter;
}

static void
on_buffer_release(void *data, struct wl_buffer *wl)
{
	(void)wl;
	struct buffer *buffer = data;
	buffer->busy = false;
}

static const struct wl_buffer_listener buffer_listener = { on_buffer_release };

static bool
create_buffers(struct lvid_player *p)
{
	int stride = p->width * 4;
	int size = stride * p->height;
	p->memory_size = (size_t)size * BUFFERS;
	int fd = memfd_create("luxos-video", MFD_CLOEXEC);
	if (fd < 0) {
		return false;
	}
	if (ftruncate(fd, p->memory_size) == 0) {
		p->memory = mmap(NULL, p->memory_size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	}
	if (!p->memory || p->memory == MAP_FAILED) {
		p->memory = NULL;
		close(fd);
		return false;
	}
	struct wl_shm_pool *pool = wl_shm_create_pool(p->shm, fd, p->memory_size);
	for (int i = 0; i < BUFFERS; i++) {
		struct buffer *b = &p->buffers[i];
		b->pixels = p->memory + (size_t)size * i;
		b->wl = wl_shm_pool_create_buffer(pool, size * i, p->width, p->height, stride, WL_SHM_FORMAT_XRGB8888);
		wl_buffer_add_listener(b->wl, &buffer_listener, b);
	}
	wl_shm_pool_destroy(pool);
	close(fd);
	return true;
}

static struct buffer *
free_buffer(struct lvid_player *p)
{
	for (int i = 0; i < BUFFERS; i++) {
		struct buffer *buffer = &p->buffers[i];
		/* the picture on the screen stays untouched: a new monitor may show it again */
		if (!buffer->busy && buffer != p->last) {
			return buffer;
		}
	}
	return NULL;
}

/* ---- the video on a monitor ---- */

static void
on_frame(void *data, struct wl_callback *callback, uint32_t time)
{
	(void)time;
	struct target *t = data;
	wl_callback_destroy(callback);
	t->callback = NULL;
	t->player->state = LVID_SHOWING;
}

static const struct wl_callback_listener frame_listener = { on_frame };

static void
present(struct target *t, struct buffer *buffer)
{
	if (!t->callback) {
		t->callback = wl_surface_frame(t->surface);
		wl_callback_add_listener(t->callback, &frame_listener, t);
	}
	wl_surface_attach(t->surface, buffer->wl, 0, 0);
	wl_surface_damage_buffer(t->surface, 0, 0, INT32_MAX, INT32_MAX);
	wl_surface_commit(t->surface);
	buffer->busy = true;
}

/* Fills the monitor and cuts off what does not fit, like the wallpaper mode "fill". */
static void
set_crop(struct target *t, int width, int height)
{
	double video_width = t->player->width;
	double video_height = t->player->height;
	double scale = (double)width / video_width;
	if (video_height * scale < height) {
		scale = (double)height / video_height;
	}
	double crop_width = width / scale;
	double crop_height = height / scale;
	wp_viewport_set_source(t->viewport,
		wl_fixed_from_double((video_width - crop_width) / 2), wl_fixed_from_double((video_height - crop_height) / 2),
		wl_fixed_from_double(crop_width), wl_fixed_from_double(crop_height));
	wp_viewport_set_destination(t->viewport, width, height);
}

static struct target *
find_target(struct lvid_player *p, struct wl_surface *desktop)
{
	struct target *t = p->targets;
	while (t && t->desktop != desktop) {
		t = t->next;
	}
	return t;
}

static struct target *
create_target(struct lvid_player *p, struct wl_surface *desktop)
{
	struct target *t = calloc(1, sizeof *t);
	if (!t) {
		return NULL;
	}
	t->player = p;
	t->desktop = desktop;
	t->surface = wl_compositor_create_surface(p->compositor);
	t->subsurface = wl_subcompositor_get_subsurface(p->subcompositor, t->surface, desktop);
	t->viewport = wp_viewporter_get_viewport(p->viewporter, t->surface);
	wl_subsurface_place_below(t->subsurface, desktop);
	wl_subsurface_set_desync(t->subsurface);
	/* clicks belong to the desktop */
	struct wl_region *nothing = wl_compositor_create_region(p->compositor);
	wl_surface_set_input_region(t->surface, nothing);
	wl_region_destroy(nothing);
	t->next = p->targets;
	p->targets = t;
	return t;
}

static void
destroy_target(struct target *t)
{
	if (t->callback) {
		wl_callback_destroy(t->callback);
	}
	wp_viewport_destroy(t->viewport);
	wl_subsurface_destroy(t->subsurface);
	wl_surface_destroy(t->surface);
	free(t);
}

/* ---- decoding thread ---- */

static bool
anyone_ready(struct lvid_player *p)
{
	for (struct target *t = p->targets; t; t = t->next) {
		if (!t->callback) {
			return true;
		}
	}
	return false;
}

static void
wait_for_command(struct lvid_player *p)
{
	struct pollfd fd = { .fd = p->wake_fd, .events = POLLIN };
	uint64_t count;
	poll(&fd, 1, -1);
	if (read(p->wake_fd, &count, sizeof count) < 0) {
		return;
	}
}

/* Waits for Wayland events, a command or the timeout (-1 = none). False when the connection is lost. */
static bool
wait_for_events(struct lvid_player *p, int timeout_ms)
{
	if (wl_display_prepare_read_queue(p->display, p->queue) != 0) {
		pthread_mutex_lock(&p->lock);
		int result = wl_display_dispatch_queue_pending(p->display, p->queue);
		pthread_mutex_unlock(&p->lock);
		return result >= 0;
	}
	wl_display_flush(p->display);
	struct pollfd fds[2] = {
		{ .fd = wl_display_get_fd(p->display), .events = POLLIN },
		{ .fd = p->wake_fd, .events = POLLIN },
	};
	int ready = poll(fds, 2, timeout_ms);
	if (ready > 0 && fds[0].revents) {
		if (wl_display_read_events(p->display) < 0) {
			return false;
		}
	} else {
		wl_display_cancel_read(p->display);
	}
	if (ready > 0 && fds[1].revents) {
		wait_for_command(p);
	}
	pthread_mutex_lock(&p->lock);
	int result = wl_display_dispatch_queue_pending(p->display, p->queue);
	pthread_mutex_unlock(&p->lock);
	return result >= 0;
}

static void
show_picture(struct lvid_player *p, struct buffer *buffer)
{
	pthread_mutex_lock(&p->lock);
	for (struct target *t = p->targets; t; t = t->next) {
		present(t, buffer);
	}
	p->last = buffer;
	p->frames++;
	pthread_mutex_unlock(&p->lock);
	wl_display_flush(p->display);
}

static void *
run(void *data)
{
	struct lvid_player *p = data;
	int64_t frame_ns = decoder_frame_ns(p->decoder);
	int64_t due = now_ns();
	bool ok = true;
	/* on Linux this changes only the calling thread */
	setpriority(PRIO_PROCESS, gettid(), THREAD_NICE);
	while (ok) {
		pthread_mutex_lock(&p->lock);
		bool stopping = p->stopping;
		bool playing = p->playing;
		bool ready = anyone_ready(p);
		struct buffer *buffer = free_buffer(p);
		pthread_mutex_unlock(&p->lock);
		if (stopping) {
			return NULL;
		}
		if (!playing) {
			wait_for_command(p);
			due = now_ns();
			continue;
		}
		/* nobody sees the video or the compositor still holds every buffer */
		if (!ready || !buffer) {
			ok = wait_for_events(p, -1);
			continue;
		}
		int64_t left = due - now_ns();
		if (left > 0) {
			ok = wait_for_events(p, (int)((left + 999999) / 1000000));
			continue;
		}
		if (left < -frame_ns) {
			due = now_ns();
		}
		due += frame_ns;
		ok = decoder_next(p->decoder, buffer->pixels, p->width * 4);
		if (ok) {
			show_picture(p, buffer);
		}
	}
	pthread_mutex_lock(&p->lock);
	p->state = LVID_FAILED;
	pthread_mutex_unlock(&p->lock);
	return NULL;
}

/* ---- public functions ---- */

struct lvid_player *
lvid_open(struct wl_display *display, const char *path)
{
	struct lvid_player *p = calloc(1, sizeof *p);
	if (!p) {
		return NULL;
	}
	pthread_mutex_init(&p->lock, NULL);
	p->display = display;
	p->wake_fd = eventfd(0, EFD_CLOEXEC | EFD_NONBLOCK);
	p->decoder = decoder_open(path);
	if (p->wake_fd < 0 || !p->decoder) {
		lvid_close(p);
		return NULL;
	}
	p->width = decoder_width(p->decoder);
	p->height = decoder_height(p->decoder);
	if (!bind_globals(p) || !create_buffers(p)) {
		lvid_close(p);
		return NULL;
	}
	p->thread_started = pthread_create(&p->thread, NULL, run, p) == 0;
	if (!p->thread_started) {
		lvid_close(p);
		return NULL;
	}
	return p;
}

int
lvid_show(struct lvid_player *p, struct wl_surface *desktop, int width, int height)
{
	pthread_mutex_lock(&p->lock);
	struct target *t = find_target(p, desktop);
	if (!t) {
		t = create_target(p, desktop);
	}
	if (t && (t->width != width || t->height != height)) {
		t->width = width;
		t->height = height;
		set_crop(t, width, height);
		/* a paused video has to appear on a new monitor too */
		if (p->last) {
			present(t, p->last);
		}
	}
	pthread_mutex_unlock(&p->lock);
	wake(p);
	return t != NULL;
}

void
lvid_hide(struct lvid_player *p, struct wl_surface *desktop)
{
	pthread_mutex_lock(&p->lock);
	struct target **link = &p->targets;
	while (*link && (*link)->desktop != desktop) {
		link = &(*link)->next;
	}
	struct target *t = *link;
	if (t) {
		*link = t->next;
		destroy_target(t);
	}
	pthread_mutex_unlock(&p->lock);
}

void
lvid_play(struct lvid_player *p, int playing)
{
	pthread_mutex_lock(&p->lock);
	p->playing = playing;
	pthread_mutex_unlock(&p->lock);
	wake(p);
}

int
lvid_state(struct lvid_player *p)
{
	pthread_mutex_lock(&p->lock);
	int state = p->state;
	pthread_mutex_unlock(&p->lock);
	return state;
}

int
lvid_frames(struct lvid_player *p)
{
	pthread_mutex_lock(&p->lock);
	int frames = p->frames;
	pthread_mutex_unlock(&p->lock);
	return frames;
}

static void
destroy_wayland(struct lvid_player *p)
{
	while (p->targets) {
		struct target *t = p->targets;
		p->targets = t->next;
		destroy_target(t);
	}
	for (int i = 0; i < BUFFERS; i++) {
		if (p->buffers[i].wl) {
			wl_buffer_destroy(p->buffers[i].wl);
		}
	}
	if (p->viewporter) {
		wp_viewporter_destroy(p->viewporter);
	}
	if (p->shm) {
		wl_shm_destroy(p->shm);
	}
	if (p->subcompositor) {
		wl_subcompositor_destroy(p->subcompositor);
	}
	if (p->compositor) {
		wl_compositor_destroy(p->compositor);
	}
	if (p->registry) {
		wl_registry_destroy(p->registry);
	}
	if (p->wrapper) {
		wl_proxy_wrapper_destroy(p->wrapper);
	}
	if (p->queue) {
		wl_event_queue_destroy(p->queue);
	}
}

void
lvid_close(struct lvid_player *p)
{
	if (p->thread_started) {
		pthread_mutex_lock(&p->lock);
		p->stopping = true;
		pthread_mutex_unlock(&p->lock);
		wake(p);
		pthread_join(p->thread, NULL);
	}
	destroy_wayland(p);
	if (p->memory) {
		munmap(p->memory, p->memory_size);
	}
	if (p->decoder) {
		decoder_close(p->decoder);
	}
	if (p->wake_fd >= 0) {
		close(p->wake_fd);
	}
	pthread_mutex_destroy(&p->lock);
	free(p);
}
