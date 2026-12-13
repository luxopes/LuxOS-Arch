/* Virtualni mys (wlr-virtual-pointer-unstable-v1) pro agenta LuxAI (luxos-input): presun na misto v rozvrzeni
 * monitoru, tlacitka a kolecko. Kompozitor ji da jen programum z allowlistu (luxwm privileged.conf, "input"). */
#define _GNU_SOURCE
#include <linux/input-event-codes.h>
#include <string.h>
#include "internal.h"
#include "wlr-virtual-pointer-unstable-v1-client-protocol.h"

static struct zwlr_virtual_pointer_manager_v1 *manager;
static struct zwlr_virtual_pointer_v1 *pointer;

static bool ready(void)
{
	if (!pointer) {
		if (!manager)
			return false;
		pointer = zwlr_virtual_pointer_manager_v1_create_virtual_pointer(manager, lwl.seat);
	}
	return pointer != NULL;
}

/* Obdelnik vsech monitoru v logickych souradnicich (poloha z xdg-output); 0 = zadny monitor */
static bool layout_box(int *x0, int *y0, int *x1, int *y1)
{
	bool any = false;
	struct lwl_output *o;
	wl_list_for_each(o, &lwl.outputs, link) {
		if (o->dead || o->width <= 0 || o->height <= 0)
			continue;
		if (!any || o->x < *x0) *x0 = o->x;
		if (!any || o->y < *y0) *y0 = o->y;
		if (!any || o->x + o->width > *x1) *x1 = o->x + o->width;
		if (!any || o->y + o->height > *y1) *y1 = o->y + o->height;
		any = true;
	}
	return any;
}

/* Ukazatel na x, y v logickych souradnicich rozvrzeni (stejne jako snimek grim -s 1); 1 hotovo */
LWL_EXPORT int lwl_pointer_move(int x, int y)
{
	int x0 = 0, y0 = 0, x1 = 0, y1 = 0;
	if (!layout_box(&x0, &y0, &x1, &y1) || !ready())
		return 0;
	if (x < x0) x = x0;
	if (y < y0) y = y0;
	if (x > x1 - 1) x = x1 - 1;
	if (y > y1 - 1) y = y1 - 1;
	zwlr_virtual_pointer_v1_motion_absolute(pointer, lwl_now_ms(), (uint32_t)(x - x0), (uint32_t)(y - y0),
		(uint32_t)(x1 - x0), (uint32_t)(y1 - y0));
	zwlr_virtual_pointer_v1_frame(pointer);
	wl_display_flush(lwl.display);
	return 1;
}

/* button 1 leve, 2 prostredni, 3 prave (jako X11); state 1 stisk, 0 pusteni */
LWL_EXPORT int lwl_pointer_button(int button, int state)
{
	static const uint32_t codes[] = {BTN_LEFT, BTN_MIDDLE, BTN_RIGHT};
	if (button < 1 || button > 3 || !ready())
		return 0;
	zwlr_virtual_pointer_v1_button(pointer, lwl_now_ms(), codes[button - 1],
		state ? WL_POINTER_BUTTON_STATE_PRESSED : WL_POINTER_BUTTON_STATE_RELEASED);
	zwlr_virtual_pointer_v1_frame(pointer);
	wl_display_flush(lwl.display);
	return 1;
}

/* Kolecko: steps > 0 dolu (vpravo), < 0 nahoru (vlevo); horizontal 1 = vodorovne */
LWL_EXPORT int lwl_pointer_scroll(int steps, int horizontal)
{
	if (!ready())
		return 0;
	if (steps == 0)
		return 1;
	uint32_t axis = horizontal ? WL_POINTER_AXIS_HORIZONTAL_SCROLL : WL_POINTER_AXIS_VERTICAL_SCROLL;
	zwlr_virtual_pointer_v1_axis_source(pointer, WL_POINTER_AXIS_SOURCE_WHEEL);
	zwlr_virtual_pointer_v1_axis_discrete(pointer, lwl_now_ms(), axis, wl_fixed_from_int(15 * steps), steps);
	zwlr_virtual_pointer_v1_frame(pointer);
	wl_display_flush(lwl.display);
	return 1;
}

bool lwl_vptr_bind(struct wl_registry *registry, uint32_t name, const char *interface, uint32_t version)
{
	(void)version;
	if (strcmp(interface, zwlr_virtual_pointer_manager_v1_interface.name) != 0)
		return false;
	manager = wl_registry_bind(registry, name, &zwlr_virtual_pointer_manager_v1_interface, 1);
	lwl.vp_manager = manager;
	return true;
}

void lwl_vptr_reset(void)
{
	if (pointer)
		zwlr_virtual_pointer_v1_destroy(pointer);
	pointer = NULL;
	if (manager)
		zwlr_virtual_pointer_manager_v1_destroy(manager);
	manager = NULL;
}
