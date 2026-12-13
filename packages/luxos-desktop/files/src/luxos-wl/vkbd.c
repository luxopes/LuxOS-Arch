/* Psani textu virtualni klavesnici (virtual-keyboard-unstable-v1), napr. emoji z vyberu.
 * Jako wtype: pro kazdy text vlastni keymapa s jednou klavesou na znak (keysym U+xxxx), pak
 * stisk a pusteni kazde klavesy. Funguje pro libovolny znak bez ohledu na rozlozeni uzivatele. */
#define _GNU_SOURCE
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <glib.h>
#include <xkbcommon/xkbcommon.h>
#include "internal.h"
#include "virtual-keyboard-unstable-v1-client-protocol.h"

#define MAX_KEYS 240     /* keycody 9..248 v keymape */

static struct zwp_virtual_keyboard_v1 *keyboard;

static xkb_keysym_t keysym_for(gunichar c)
{
	switch (c) {
	case '\n': return XKB_KEY_Return;
	case '\t': return XKB_KEY_Tab;
	case '\b': return XKB_KEY_BackSpace;
	}
	return xkb_utf32_to_keysym(c);
}

/* Keymapa pro znaky textu; keys[i] = index klavesy pro i-ty znak. Vraci pocet klaves. */
static int build_keymap(const gunichar *chars, int count, int *keys, GString *map)
{
	xkb_keysym_t syms[MAX_KEYS];
	int n = 0;
	for (int i = 0; i < count; i++) {
		xkb_keysym_t sym = keysym_for(chars[i]);
		int k = 0;
		while (k < n && syms[k] != sym)
			k++;
		if (k == n) {
			if (n == MAX_KEYS)
				return -1;
			syms[n++] = sym;
		}
		keys[i] = k;
	}
	g_string_append_printf(map, "xkb_keymap {\nxkb_keycodes \"luxos\" {\nminimum = 8;\nmaximum = %d;\n", n + 9);
	for (int k = 0; k < n; k++)
		g_string_append_printf(map, "<K%d> = %d;\n", k, k + 9);
	g_string_append(map, "};\nxkb_types \"luxos\" { include \"complete\" };\n"
		"xkb_compatibility \"luxos\" { include \"complete\" };\nxkb_symbols \"luxos\" {\n");
	for (int k = 0; k < n; k++) {
		char name[64];
		if (xkb_keysym_get_name(syms[k], name, sizeof name) < 0)
			return -1;
		g_string_append_printf(map, "key <K%d> {[ %s ]};\n", k, name);
	}
	g_string_append(map, "};\n};\n");
	return n;
}

static bool upload(GString *map)
{
	size_t size = map->len + 1;
	int fd = lwl_shm_fd(size);
	if (fd < 0)
		return false;
	bool ok = write(fd, map->str, size) == (ssize_t)size;
	if (ok)
		zwp_virtual_keyboard_v1_keymap(keyboard, WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1, fd, (uint32_t)size);
	close(fd);
	return ok;
}

/* Napise text do okna s fokusem; 1 hotovo, 0 neumime (chybi protokol nebo prilis mnoho ruznych znaku). */
LWL_EXPORT int lwl_type(const char *text)
{
	if (!text || !g_utf8_validate(text, -1, NULL))
		return 0;
	if (!keyboard) {
		if (!lwl.vk_manager || !lwl.seat)
			return 0;
		keyboard = zwp_virtual_keyboard_manager_v1_create_virtual_keyboard(lwl.vk_manager, lwl.seat);
	}
	/* prazdny text jen pripravi klavesnici (seat ji ohlasi klientum predem) */
	if (!*text) {
		wl_display_flush(lwl.display);
		return 1;
	}
	glong count = 0;
	gunichar *chars = g_utf8_to_ucs4_fast(text, -1, &count);
	int *keys = g_new(int, count);
	GString *map = g_string_new(NULL);
	int n = build_keymap(chars, (int)count, keys, map);
	int ok = n > 0 && upload(map);
	if (ok) {
		uint32_t t = lwl_now_ms();
		zwp_virtual_keyboard_v1_modifiers(keyboard, 0, 0, 0, 0);
		for (glong i = 0; i < count; i++) {
			zwp_virtual_keyboard_v1_key(keyboard, t, (uint32_t)keys[i] + 1, WL_KEYBOARD_KEY_STATE_PRESSED);
			zwp_virtual_keyboard_v1_key(keyboard, t, (uint32_t)keys[i] + 1, WL_KEYBOARD_KEY_STATE_RELEASED);
		}
		wl_display_flush(lwl.display);
	}
	g_string_free(map, TRUE);
	g_free(keys);
	g_free(chars);
	return ok;
}

/* ---- klavesove zkratky (luxos-input key) ---- */

static const struct { const char *name; uint32_t mask; } MODIFIERS[] = {
	{"shift", 1}, {"ctrl", 4}, {"control", 4}, {"alt", 8}, {"super", 64}, {"meta", 64}, {"win", 64},
};

/* Bezne prezdivky klaves (agent je zna z xdotool i z beznych zkratek) */
static const struct { const char *alias; const char *sym; } ALIASES[] = {
	{"enter", "Return"}, {"return", "Return"}, {"esc", "Escape"}, {"escape", "Escape"}, {"del", "Delete"},
	{"delete", "Delete"}, {"backspace", "BackSpace"}, {"tab", "Tab"}, {"space", "space"}, {"pgup", "Prior"},
	{"pageup", "Prior"}, {"pgdn", "Next"}, {"pagedown", "Next"}, {"up", "Up"}, {"down", "Down"},
	{"left", "Left"}, {"right", "Right"}, {"home", "Home"}, {"end", "End"}, {"insert", "Insert"},
	{"plus", "plus"}, {"minus", "minus"},
};

static xkb_keysym_t key_sym(const char *name)
{
	for (size_t i = 0; i < sizeof ALIASES / sizeof *ALIASES; i++)
		if (g_ascii_strcasecmp(name, ALIASES[i].alias) == 0)
			name = ALIASES[i].sym;
	xkb_keysym_t sym = xkb_keysym_from_name(name, XKB_KEYSYM_NO_FLAGS);
	if (sym == XKB_KEY_NoSymbol)
		sym = xkb_keysym_from_name(name, XKB_KEYSYM_CASE_INSENSITIVE);
	if (sym == XKB_KEY_NoSymbol && g_utf8_validate(name, -1, NULL) && g_utf8_strlen(name, -1) == 1)
		sym = xkb_utf32_to_keysym(g_utf8_get_char(name));
	return sym;
}

/* Keymapa: <K0>..<K3> modifikatory (Shift, Control, Alt, Super), <K4> klavesa zkratky */
LWL_EXPORT int lwl_key(const char *combo)
{
	if (!combo || !*combo || strlen(combo) > 200 || !g_utf8_validate(combo, -1, NULL))
		return 0;
	if (!keyboard) {
		if (!lwl.vk_manager || !lwl.seat)
			return 0;
		keyboard = zwp_virtual_keyboard_manager_v1_create_virtual_keyboard(lwl.vk_manager, lwl.seat);
	}
	/* "ctrl++" = Ctrl a plus: posledni cast muze byt i samotne "+" */
	gchar **parts = g_strsplit(combo, "+", -1);
	int count = (int)g_strv_length(parts);
	if (count >= 2 && parts[count - 1][0] == 0 && parts[count - 2][0] == 0) {
		g_free(parts[count - 2]);
		parts[count - 2] = g_strdup("plus");
		g_free(parts[count - 1]);
		parts[count - 1] = NULL;
		count--;
	}
	bool used[4] = {false, false, false, false};
	static const char *mod_syms[4] = {"Shift_L", "Control_L", "Alt_L", "Super_L"};
	static const uint32_t mod_masks[4] = {1, 4, 8, 64};
	static const char *mod_maps[4] = {"Shift", "Control", "Mod1", "Mod4"};
	xkb_keysym_t sym = XKB_KEY_NoSymbol;
	int ok = count > 0;
	for (int i = 0; ok && i < count; i++) {
		const char *part = parts[i];
		uint32_t modifier = 0;
		for (size_t m = 0; m < sizeof MODIFIERS / sizeof *MODIFIERS; m++)
			if (g_ascii_strcasecmp(part, MODIFIERS[m].name) == 0)
				modifier = MODIFIERS[m].mask;
		if (modifier && i < count - 1) {
			for (int k = 0; k < 4; k++)
				if (mod_masks[k] == modifier)
					used[k] = true;
			continue;
		}
		if (i != count - 1 || !*part) {
			ok = 0;
			break;
		}
		/* posledni cast je klavesa, i kdyz je to modifikator ("super" = samotny Super) */
		sym = key_sym(part);
		ok = sym != XKB_KEY_NoSymbol;
	}
	g_strfreev(parts);
	if (!ok)
		return 0;
	char name[64];
	if (xkb_keysym_get_name(sym, name, sizeof name) < 0)
		return 0;
	GString *map = g_string_new("xkb_keymap {\nxkb_keycodes \"luxos\" {\nminimum = 8;\nmaximum = 14;\n"
		"<K0> = 9;\n<K1> = 10;\n<K2> = 11;\n<K3> = 12;\n<K4> = 13;\n};\n"
		"xkb_types \"luxos\" { include \"complete\" };\n"
		"xkb_compatibility \"luxos\" { include \"complete\" };\nxkb_symbols \"luxos\" {\n");
	for (int k = 0; k < 4; k++)
		g_string_append_printf(map, "key <K%d> {[ %s ]};\nmodifier_map %s { <K%d> };\n", k, mod_syms[k], mod_maps[k], k);
	g_string_append_printf(map, "key <K4> {[ %s ]};\n};\n};\n", name);
	ok = upload(map);
	g_string_free(map, TRUE);
	if (!ok)
		return 0;
	/* Keycode Waylandu = keycode xkb - 8 */
	uint32_t t = lwl_now_ms();
	uint32_t held = 0;
	zwp_virtual_keyboard_v1_modifiers(keyboard, 0, 0, 0, 0);
	for (int k = 0; k < 4; k++)
		if (used[k]) {
			zwp_virtual_keyboard_v1_key(keyboard, t, (uint32_t)(9 + k - 8), WL_KEYBOARD_KEY_STATE_PRESSED);
			held |= mod_masks[k];
			zwp_virtual_keyboard_v1_modifiers(keyboard, held, 0, 0, 0);
		}
	zwp_virtual_keyboard_v1_key(keyboard, t, 13 - 8, WL_KEYBOARD_KEY_STATE_PRESSED);
	zwp_virtual_keyboard_v1_key(keyboard, t, 13 - 8, WL_KEYBOARD_KEY_STATE_RELEASED);
	for (int k = 3; k >= 0; k--)
		if (held & mod_masks[k]) {
			zwp_virtual_keyboard_v1_key(keyboard, t, (uint32_t)(9 + k - 8), WL_KEYBOARD_KEY_STATE_RELEASED);
			held &= ~mod_masks[k];
			zwp_virtual_keyboard_v1_modifiers(keyboard, held, 0, 0, 0);
		}
	wl_display_flush(lwl.display);
	return 1;
}

bool lwl_vkbd_bind(struct wl_registry *registry, uint32_t name, const char *interface, uint32_t version)
{
	(void)version;
	if (strcmp(interface, zwp_virtual_keyboard_manager_v1_interface.name) != 0)
		return false;
	lwl.vk_manager = wl_registry_bind(registry, name, &zwp_virtual_keyboard_manager_v1_interface, 1);
	return true;
}

void lwl_vkbd_reset(void)
{
	if (keyboard)
		zwp_virtual_keyboard_v1_destroy(keyboard);
	keyboard = NULL;
	if (lwl.vk_manager)
		zwp_virtual_keyboard_manager_v1_destroy(lwl.vk_manager);
}
