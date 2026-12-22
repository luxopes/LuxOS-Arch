/*
 * libluxos-video: plays a silent looping video under the surfaces of luxos-backdrop.
 *
 * One player decodes one file and shows it on any number of monitors. Every monitor gets a
 * wl_subsurface below its desktop surface, so icons stay on top. Decoding runs in its own thread
 * and stops by itself when no monitor shows the video.
 *
 * All functions are called from the main thread.
 */
#ifndef LUXOS_VIDEO_H
#define LUXOS_VIDEO_H

#include <wayland-client.h>

#define LVID_EXPORT __attribute__((visibility("default")))

enum lvid_state {
	LVID_LOADING = 0,
	LVID_SHOWING = 1,
	LVID_FAILED = 2,
};

struct lvid_player;

/* NULL when the compositor or the file cannot be used. The player starts paused. */
LVID_EXPORT struct lvid_player *lvid_open(struct wl_display *display, const char *path);

/* Shows the video under a desktop surface of this size, or changes the size.
 * The desktop surface has to be committed afterwards. */
LVID_EXPORT int lvid_show(struct lvid_player *player, struct wl_surface *desktop, int width, int height);
LVID_EXPORT void lvid_hide(struct lvid_player *player, struct wl_surface *desktop);

LVID_EXPORT void lvid_play(struct lvid_player *player, int playing);
LVID_EXPORT int lvid_state(struct lvid_player *player);

/* Number of frames shown so far, for tests. */
LVID_EXPORT int lvid_frames(struct lvid_player *player);

LVID_EXPORT void lvid_close(struct lvid_player *player);

#endif
