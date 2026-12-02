/*
 * Vyber rendereru, ktery funguje vsude.
 *
 * Automaticky vyber wlroots zkousi gles2 a vulkan a na pixman prejde jen bez render node.
 * Ve VM bez 3D (virtio-gpu bez virgl, vmwgfx bez 3D) nebo jen s llvmpipe render node existuje,
 * gles2 softwarovy ovladac odmitne a kompozitor by skoncil s cernou obrazovkou. Proto 3D
 * zjistujeme sami, gles2 zkousime jen kdyz ma sanci, jinak pixman se softwarovym kurzorem
 * (hardwarovy kurzor ve VM casto ukazuje vedle). WLR_RENDERER ma prednost, ale pri selhani
 * taky spadne na pixman.
 * Kdyz gles2 presto skonci na softwarovem Mesa (kms_swrast/llvmpipe, napr. GPU bez ovladace),
 * je pomalejsi a o ~90 MB vetsi nez pixman (WP-1, virtio-gpu bez virgl), takze ho zahodime.
 */
#define _GNU_SOURCE
#include "internal.h"
#include <EGL/egl.h>
#include <GLES2/gl2.h>
#include <fcntl.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <virtgpu_drm.h>
#include <vmwgfx_drm.h>
#include <wlr/backend.h>
#include <wlr/render/allocator.h>
#include <wlr/render/egl.h>
#include <wlr/render/gles2.h>
#include <wlr/render/pixman.h>
#include <wlr/render/wlr_renderer.h>
#include <wlr/util/log.h>
#include <xf86drm.h>

/* Stejny render node, jaky si otevre wlroots: WLR_RENDER_DRM_DEVICE, bez DRM backendu (headless, vnoreny)
 * jinak prvni v poradi drmGetDevices2 */
static int
open_render_node(void)
{
	const char *forced = getenv("WLR_RENDER_DRM_DEVICE");
	if (forced && *forced) {
		return open(forced, O_RDWR | O_CLOEXEC);
	}
	drmDevice *devices[64];
	int n = drmGetDevices2(0, devices, 64);
	int fd = -1;
	for (int i = 0; i < n; i++) {
		if (fd < 0 && devices[i]->available_nodes & (1 << DRM_NODE_RENDER)) {
			fd = open(devices[i]->nodes[DRM_NODE_RENDER], O_RDWR | O_CLOEXEC);
		}
	}
	if (n > 0) {
		drmFreeDevices(devices, n);
	}
	return fd;
}

/* Ovladac bez 3D, i kdyz ma render node; NULL = gles2 ma smysl zkusit */
static const char *
driver_no_3d(int fd)
{
	drmVersion *version = drmGetVersion(fd);
	if (!version) {
		return NULL;
	}
	const char *reason = NULL;
	if (!strcmp(version->name, "virtio_gpu")) {
		uint64_t has_3d = 0;
		struct drm_virtgpu_getparam param = {
			.param = VIRTGPU_PARAM_3D_FEATURES,
			.value = (uintptr_t)&has_3d,
		};
		if (drmIoctl(fd, DRM_IOCTL_VIRTGPU_GETPARAM, &param) || !has_3d) {
			reason = "virtio-gpu without virgl";
		}
	} else if (!strcmp(version->name, "vmwgfx")) {
		struct drm_vmw_getparam_arg arg = { .param = DRM_VMW_PARAM_3D };
		if (drmCommandWriteRead(fd, DRM_VMW_GET_PARAM, &arg, sizeof(arg))
				|| !arg.value) {
			reason = "vmwgfx without 3D";
		}
	}
	drmFreeVersion(version);
	return reason;
}

/* Proc 3D nejde pouzit, NULL = gles2 ma smysl zkusit */
static const char *
no_3d_reason(int drm_fd)
{
	/* WLR_RENDER_DRM_DEVICE ma ve wlroots prednost i pred GPU displeje */
	const char *forced = getenv("WLR_RENDER_DRM_DEVICE");
	if (drm_fd < 0 || (forced && *forced)) {
		/* headless/vnoreny, treba v kontejneru ve VM bez 3D: zkontrolovat render node, ktery dostane wlroots */
		int fd = open_render_node();
		if (fd < 0) {
			return "no DRM render node";
		}
		const char *reason = driver_no_3d(fd);
		close(fd);
		return reason;
	}

	char *render_node = drmGetRenderDeviceNameFromFd(drm_fd);
	if (!render_node) {
		/* bochs-drm (QEMU std VGA), simpledrm, cirrus... */
		return "no DRM render node";
	}
	free(render_node);
	return driver_no_3d(drm_fd);
}

/* EGL jen od Mesy, kdyz obraz nebezi na NVIDIA: wlroots pri vytvareni rendereru vola eglQueryDevicesEXT a libglvnd
 * pritom nacte i EGL NVIDIA, ktery otevre /dev/nvidia0 a nvidiactl - dedikovana grafika notebooku (hybridni AMD/Intel
 * + NVIDIA) se pak nikdy neuspi (runtime PM "active", Acer s GTX 1650 2026-11-30: ~15 W na baterii i se Sporicem).
 * Promenna jen pro kompozitor: po vytvoreni rendereru se vrati, at ji nededi Xwayland ani spoustene aplikace a hry. */
#define MESA_EGL_VENDOR "/usr/share/glvnd/egl_vendor.d/50_mesa.json"

static bool
egl_mesa_only_begin(int drm_fd)
{
	if (getenv("__EGL_VENDOR_LIBRARY_FILENAMES") || getenv("__EGL_VENDOR_LIBRARY_DIRS")
			|| access(MESA_EGL_VENDOR, R_OK) != 0) {
		return false;
	}
	int fd = drm_fd >= 0 ? drm_fd : open_render_node();
	if (fd < 0) {
		return false;
	}
	drmVersion *version = drmGetVersion(fd);
	bool nvidia = version && !strncmp(version->name, "nvidia", 6);
	if (version) {
		drmFreeVersion(version);
	}
	if (fd != drm_fd) {
		close(fd);
	}
	if (nvidia) {
		return false;
	}
	setenv("__EGL_VENDOR_LIBRARY_FILENAMES", MESA_EGL_VENDOR, 1);
	return true;
}

static void
egl_mesa_only_end(bool set)
{
	if (set) {
		unsetenv("__EGL_VENDOR_LIBRARY_FILENAMES");
	}
}

static char gl_name[128];

/* Mesa bez ovladace pro dane GPU spadne na softwarovy rasterizer (llvmpipe, softpipe, kms_swrast).
 * Jmeno GPU si nechame pro radek s volbou rendereru (hlaseni chyb na konkretnim GPU). */
static bool
gles2_is_software(struct wlr_renderer *renderer)
{
	struct wlr_egl *egl = wlr_gles2_renderer_get_egl(renderer);
	EGLDisplay display = wlr_egl_get_display(egl);
	if (!eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, wlr_egl_get_context(egl))) {
		return false;
	}
	const char *name = (const char *)glGetString(GL_RENDERER);
	snprintf(gl_name, sizeof(gl_name), "%s", name ? name : "?");
	bool software = name && (strstr(name, "llvmpipe") || strstr(name, "softpipe")
		|| strstr(name, "swrast"));
	if (software) {
		wlr_log(WLR_ERROR, "luxcomp: gles2 runs on %s", name);
	}
	eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
	return software;
}

static const char *
renderer_name(struct wlr_renderer *renderer)
{
	if (wlr_renderer_is_gles2(renderer)) {
		return "gles2";
	}
	if (wlr_renderer_is_pixman(renderer)) {
		return "pixman";
	}
	return "vulkan";
}

static bool
create_allocator(struct wlr_backend *backend, struct wlr_renderer *renderer,
		struct wlr_allocator **allocator)
{
	*allocator = wlr_allocator_autocreate(backend, renderer);
	if (!*allocator) {
		wlr_log(WLR_ERROR, "luxcomp: no allocator for the %s renderer",
			renderer_name(renderer));
		wlr_renderer_destroy(renderer);
		return false;
	}
	return true;
}

struct wlr_renderer *
renderer_create(struct wlr_backend *backend, struct wlr_allocator **allocator,
		bool *software_out)
{
	bool software;
	struct wlr_renderer *renderer = NULL;
	const char *reason = NULL;
	const char *forced = getenv("WLR_RENDERER");

	bool mesa_only = egl_mesa_only_begin(wlr_backend_get_drm_fd(backend));
	if (forced && *forced) {
		renderer = wlr_renderer_autocreate(backend);
		egl_mesa_only_end(mesa_only);
		mesa_only = false;
		if (renderer && create_allocator(backend, renderer, allocator)) {
			if (wlr_renderer_is_gles2(renderer)) {
				gles2_is_software(renderer);
			}
			goto done;
		}
		if (!strcmp(forced, "pixman")) {
			return NULL;
		}
		reason = "the renderer from WLR_RENDERER failed";
	} else {
		reason = no_3d_reason(wlr_backend_get_drm_fd(backend));
		if (!reason) {
			/* jen gles2: vulkan neni otestovany a llvmpipe wlroots odmitne */
			setenv("WLR_RENDERER", "gles2", 1);
			renderer = wlr_renderer_autocreate(backend);
			unsetenv("WLR_RENDERER");
			egl_mesa_only_end(mesa_only);
			mesa_only = false;
			if (renderer && gles2_is_software(renderer)) {
				wlr_renderer_destroy(renderer);
				renderer = NULL;
				reason = "no 3D driver (gles2 would be software)";
			} else if (renderer && create_allocator(backend, renderer, allocator)) {
				goto done;
			} else {
				reason = "no usable 3D driver (gles2 failed)";
			}
		}
	}

	egl_mesa_only_end(mesa_only);
	renderer = wlr_pixman_renderer_create();
	if (!renderer || !create_allocator(backend, renderer, allocator)) {
		return NULL;
	}
done:
	software = wlr_renderer_is_pixman(renderer);
	if (software) {
		setenv("WLR_NO_HARDWARE_CURSORS", "1", 1);
	}
	/* WLR_ERROR, aby volba byla v kazdem logu */
	wlr_log(WLR_ERROR, "luxcomp: renderer %s%s%s%s%s%s%s", renderer_name(renderer),
		gl_name[0] && !software ? " on " : "", gl_name[0] && !software ? gl_name : "",
		software ? " + software cursor" : "",
		reason ? " (" : forced && *forced ? " (WLR_RENDERER)" : "",
		reason ? reason : "", reason ? ")" : "");
	*software_out = software;
	return renderer;
}
