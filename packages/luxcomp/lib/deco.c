/*
 * Zahlavi oken kreslene kompozitorem (semafor vlevo, nazev uprostred), stin, obrys a zaoblene dolni
 * rohy. Barvy a rozmery nastavuje politika pres luxcomp_theme_set(); vychozi hodnoty nize jsou
 * svetly vzhled LuxOS (luxos_tokens TITLEBAR). Rozmery jsou stejne jako u zahlavi GTK (luxos-themes),
 * aby okno s vlastnim zahlavim a okno se zahlavim kompozitoru vypadala stejne.
 *
 * Barva zahlavi navazuje na obsah okna: jednobarevny neutralni horni radek klienta (tmavy terminal =
 * tmave zahlavi), jinak svetla nebo tmava barva podle jasu klienta, u neznameho klienta barva motivu.
 */
#define _GNU_SOURCE
#include <cairo.h>
#include <drm_fourcc.h>
#include <math.h>
#include <pango/pangocairo.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <wlr/interfaces/wlr_buffer.h>
#include <wlr/render/allocator.h>
#include <wlr/render/drm_format_set.h>
#include <wlr/render/pass.h>
#include <wlr/render/wlr_renderer.h>
#include <wlr/render/wlr_texture.h>
#include <wlr/types/wlr_compositor.h>
#include <wlr/types/wlr_linux_drm_syncobj_v1.h>
#include <wlr/types/wlr_output.h>
#include <wlr/types/wlr_output_layout.h>
#include <wlr/types/wlr_scene.h>
#include <wlr/types/wlr_xdg_shell.h>
#include "internal.h"

/* [0] neaktivni, [1] aktivni okno; u inkoustu [0] svetle, [1] tmave zahlavi; [0] bezne, [1] nizke zahlavi */
static struct {
	int title_height[2], inset[2], radius, button, spacing;
	int side, style;	/* LUXCOMP_THEME_BUTTON_SIDE, LUXCOMP_THEME_BUTTON_STYLE */
	int shadow_size[2], shadow_offset[2];
	uint32_t bg[2], bg_light, bg_dark, text[2][2], button_inactive[2], ring[2], shadow[2];
	uint32_t close, minimize, maximize, separator, glyph, accent, border;
	char *font;
} theme = {
	.title_height = { 38, 30 },
	.inset = { 20, 14 },
	.radius = 12,
	.button = 12,
	.spacing = 8,
	.shadow_size = { 24, 40 },
	.shadow_offset = { -1, -1 },
	.bg = { 0xfff2f2f7, 0xfff2f2f7 },
	.bg_light = 0xfff2f2f7,
	.bg_dark = 0xff21242b,
	.text = { { 0x731d1d2b, 0xff1d1d2b }, { 0x73f4f4fa, 0xfff4f4fa } },
	.button_inactive = { 0x38000000, 0x38ffffff },
	.ring = { 0x1a000000, 0x1affffff },
	.shadow = { 0x2e000000, 0x59000000 },
	.close = 0xffff5f57,
	.minimize = 0xfffebc2e,
	.maximize = 0xff28c840,
	.glyph = 0xb33c140a,
	.accent = 0xff3d7bff,
	.border = 0x33000000,
};

/* Povrch klienta pod rohem okna: kopie rohu se cte znovu, jen kdyz se zmenil (commit s poskozenim v rohu) */
#define CORNER_SURFACES 8
struct corner_src {
	struct wlr_surface *surface;
	uint32_t seq;
	int x, y;		/* poloha vuci korenovemu povrchu */
};

struct deco {
	struct view *view;
	struct wlr_scene_buffer *node;
	struct shadow *shadow, *outline;
	/* zaoblene dolni rohy: obsah oriznuty nad dolnim pruhem, pruh mezi rohy (druhy strom
	 * stejneho povrchu) a dva rohy jako kopie pixelu klienta (koren i podpovrchy) s maskou */
	struct wlr_scene_tree *strip;
	struct wlr_surface *strip_surface;
	struct wlr_scene_buffer *corner[2];
	struct wlr_buffer *held[3];	/* zobrazene buffery: zahlavi, rohy (show_buffer) */
	struct wlr_box corner_geo;
	int corner_px;
	struct corner_src src[2][CORNER_SURFACES];	/* povrchy, ze kterych je kopie rohu */
	int n_src[2];
	/* poskozeni povrchu plati pro posledni commit a zustava, dokud neprijde dalsi: commit (seq), jehoz
	 * poskozeni uz vzorkovani zahlavi zpracovalo, jinak by kazde deco_update cetlo pixely znovu
	 * a casovac vzorkovani se natahoval porad dokola (5x za sekundu u kazdeho okna) */
	uint32_t sample_seq;
	bool rounded;
	int width, height, scale, hover;
	bool active, square, compact;
	int widget_radius;
	bool ssd;		/* false = the client draws its title bar: only shadow and corners */
	char *title;
	/* barva klienta pod zahlavim (0 = neznama), cteni nejvys 5x za sekundu, posledni zmena casovacem */
	uint32_t client_bg;
	struct wlr_box sampled_geo;
	int64_t sampled_ms;
	struct wl_event_source *sample_timer;
};

static struct deco *hovered;

/* Scena buffer po nahrani do GPU (gles2) pusti a necha si jen texturu, material (blur.c) pak zahlavi a rohy
 * okna pod plochou nevidi. Proto zobrazeny buffer drzime sami; s pixman to dela textura sama. */
static void
show_buffer(struct wlr_scene_buffer *node, struct wlr_buffer **held, struct wlr_buffer *buffer)
{
	wlr_scene_buffer_set_buffer(node, buffer);
	if (*held) {
		wlr_buffer_unlock(*held);
	}
	*held = buffer ? wlr_buffer_lock(buffer) : NULL;
}

/* ---- wlr_buffer nad pameti cairo ---- */

struct cairo_buffer {
	struct wlr_buffer base;
	cairo_surface_t *surface;
};

static void
cbuf_destroy(struct wlr_buffer *b)
{
	struct cairo_buffer *cb = wl_container_of(b, cb, base);
	wlr_buffer_finish(b);
	cairo_surface_destroy(cb->surface);
	free(cb);
}

static bool
cbuf_begin(struct wlr_buffer *b, uint32_t flags, void **data, uint32_t *format,
		size_t *stride)
{
	struct cairo_buffer *cb = wl_container_of(b, cb, base);
	if (flags & WLR_BUFFER_DATA_PTR_ACCESS_WRITE) {
		return false;
	}
	*data = cairo_image_surface_get_data(cb->surface);
	*format = DRM_FORMAT_ARGB8888;
	*stride = cairo_image_surface_get_stride(cb->surface);
	return true;
}

static void
cbuf_end(struct wlr_buffer *b)
{
}

static const struct wlr_buffer_impl cbuf_impl = {
	.destroy = cbuf_destroy,
	.begin_data_ptr_access = cbuf_begin,
	.end_data_ptr_access = cbuf_end,
};

struct wlr_buffer *
cairo_buffer_create(int w, int h, cairo_surface_t **surface)
{
	*surface = NULL;
	if (w <= 0 || h <= 0 || w > 16384 || h > 16384) {
		return NULL;
	}
	struct cairo_buffer *cb = calloc(1, sizeof(*cb));
	if (!cb) {
		return NULL;
	}
	cb->surface = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, w, h);
	if (!cb->surface || cairo_surface_status(cb->surface) != CAIRO_STATUS_SUCCESS) {
		if (cb->surface) {
			cairo_surface_destroy(cb->surface);
		}
		free(cb);
		return NULL;
	}
	wlr_buffer_init(&cb->base, &cbuf_impl, w, h);
	*surface = cb->surface;
	return &cb->base;
}

/* ---- kresleni zahlavi ---- */

static void
set_color(cairo_t *cr, uint32_t argb)
{
	cairo_set_source_rgba(cr, (argb >> 16 & 0xff) / 255.0, (argb >> 8 & 0xff) / 255.0,
		(argb & 0xff) / 255.0, (argb >> 24) / 255.0);
}

static int
title_height(struct deco *d)
{
	return theme.title_height[d->view->compact];
}

/* Tlacitka zleva doprava: vlevo zavrit, minimalizovat, maximalizovat (macOS), vpravo minimalizovat,
 * maximalizovat, zavrit (Windows, GTK ":minimize,maximize,close") */
static int
slot_part(int slot)
{
	static const int left[3] = { LUXCOMP_PART_CLOSE, LUXCOMP_PART_MINIMIZE, LUXCOMP_PART_MAXIMIZE };
	static const int right[3] = { LUXCOMP_PART_MINIMIZE, LUXCOMP_PART_MAXIMIZE, LUXCOMP_PART_CLOSE };
	return theme.side ? right[slot] : left[slot];
}

/* Sirka tlacitka ve stylu ikon: jako ve Windows asi 1,2x vyska zahlavi, roste s velikosti tlacitek */
static int
cell_width(struct deco *d)
{
	return MAX(lround(theme.button * 3.8), title_height(d));
}

/* Stred tlacitka na pozici slot (0-2 zleva) */
static double
button_cx(struct deco *d, int slot)
{
	if (theme.style) {
		int cw = cell_width(d);
		return theme.side ? view_width(d->view) - (3 - slot) * cw + cw / 2.0 : slot * cw + cw / 2.0;
	}
	double pitch = theme.button + theme.spacing, inset = theme.inset[d->view->compact];
	return theme.side ? view_width(d->view) - inset - (2 - slot) * pitch : inset + slot * pitch;
}

/* Sirka pruhu s tlacitky od jejich okraje okna */
static int
buttons_span(struct deco *d)
{
	if (theme.style) {
		return 3 * cell_width(d);
	}
	return lround(theme.inset[d->view->compact] + 2 * (theme.button + theme.spacing) + theme.button / 2.0);
}

/* Levy okraj, odkud muze zacit znacka: za semaforem, u tlacitek vpravo od kraje zahlavi */
static int
lights_end(struct deco *d)
{
	return theme.side ? theme.inset[d->view->compact] - theme.button / 2 - 18 : buttons_span(d);
}

static double
luminance(uint32_t argb)
{
	return (0.2126 * (argb >> 16 & 0xff) + 0.7152 * (argb >> 8 & 0xff) + 0.0722 * (argb & 0xff)) / 255;
}

static uint32_t
bar_color(struct deco *d)
{
	return d->client_bg ? d->client_bg : theme.bg[d->active];
}

/* Inkoust podle jasu zahlavi: 1 = tmave zahlavi */
static int
ink(struct deco *d)
{
	return luminance(bar_color(d)) < 0.5;
}

/* Znak na semaforu pod ukazatelem jako v tematu X11 (luxos_tokens light_svg): x, -, + */
static void
draw_glyph(cairo_t *cr, int part, double cx, double cy)
{
	double b = theme.button, a = b * 0.25;
	set_color(cr, theme.glyph);
	cairo_set_line_width(cr, b / 8.5);
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
	if (part == LUXCOMP_PART_CLOSE) {
		a = b * 0.21;
		cairo_move_to(cr, cx - a, cy - a);
		cairo_line_to(cr, cx + a, cy + a);
		cairo_move_to(cr, cx + a, cy - a);
		cairo_line_to(cr, cx - a, cy + a);
	} else {
		cairo_move_to(cr, cx - a, cy);
		cairo_line_to(cr, cx + a, cy);
		if (part == LUXCOMP_PART_MAXIMIZE) {
			cairo_move_to(cr, cx, cy - a);
			cairo_line_to(cr, cx, cy + a);
		}
	}
	cairo_stroke(cr);
}

static PangoLayout *
title_layout(cairo_t *cr, const char *text, int px)
{
	PangoLayout *layout = pango_cairo_create_layout(cr);
	PangoFontDescription *font = pango_font_description_from_string(
		theme.font ? theme.font : "Inter Semi-Bold 13px");
	if (px) {
		pango_font_description_set_absolute_size(font, px * PANGO_SCALE);
	}
	pango_layout_set_font_description(layout, font);
	pango_font_description_free(font);
	pango_layout_set_text(layout, text, -1);
	pango_layout_set_ellipsize(layout, PANGO_ELLIPSIZE_END);
	pango_layout_set_single_paragraph_mode(layout, true);
	return layout;
}

/* Stit (12 px) znacky sandboxu */
static void
draw_shield(cairo_t *cr, double x, double y)
{
	cairo_move_to(cr, x + 6, y + 0.5);
	cairo_line_to(cr, x + 11, y + 2.5);
	cairo_curve_to(cr, x + 11, y + 7, x + 9, y + 10, x + 6, y + 11.5);
	cairo_curve_to(cr, x + 3, y + 10, x + 1, y + 7, x + 1, y + 2.5);
	cairo_close_path(cr);
	cairo_fill(cr);
}

/* Znacka aplikace v sandboxu za semaforem: stit a text v barve akcentu na jeho svetlem podkladu
 * (bezpecnostni udaj, proto hned vedle ovladani okna). Zkracuje se, aby nazvu nechala polovinu sirky.
 * Vraci pravy okraj znacky. */
static int
draw_badge(cairo_t *cr, struct deco *d, const char *text, int w, int h)
{
	int x = lights_end(d) + 18, pad = 7, glyph = 12, gap = 4;
	int max_w = w / 2 - x - 2 * pad - glyph - gap;
	if (max_w < 16) {
		return 0;
	}
	PangoLayout *layout = title_layout(cr, text, 11);
	pango_layout_set_width(layout, max_w * PANGO_SCALE);
	int tw, th;
	pango_layout_get_pixel_size(layout, &tw, &th);
	double bh = 18, bw = pad + glyph + gap + tw + pad, y = (h - bh) / 2, r = bh / 2;
	uint32_t accent = theme.accent & 0xffffff;
	cairo_new_sub_path(cr);
	cairo_arc(cr, x + r, y + r, r, M_PI / 2, 1.5 * M_PI);
	cairo_arc(cr, x + bw - r, y + r, r, 1.5 * M_PI, M_PI / 2);
	cairo_close_path(cr);
	set_color(cr, 0x26000000 | accent);
	cairo_fill(cr);
	set_color(cr, 0xff000000 | accent);
	draw_shield(cr, x + pad, (h - glyph) / 2.0);
	cairo_move_to(cr, x + pad + glyph + gap, (h - th) / 2.0);
	pango_cairo_show_layout(cr, layout);
	g_object_unref(layout);
	return x + bw;
}

/* Tvar zahlavi: horni rohy zaoblene, dolni rovne (navazuje na obsah okna) */
static void
title_path(cairo_t *cr, int w, int h, int r)
{
	cairo_new_path(cr);
	cairo_arc(cr, r, r, r, M_PI, 1.5 * M_PI);
	cairo_arc(cr, w - r, r, r, 1.5 * M_PI, 2 * M_PI);
	cairo_line_to(cr, w, h);
	cairo_line_to(cr, 0, h);
	cairo_close_path(cr);
}

/* Tlacitka jako ve Windows: cela vyska zahlavi, tenke znaky -, ctverec, x v barve nazvu; pod ukazatelem
 * jemny podklad, u zavreni cerveny s bilym znakem */
static void
draw_icon_buttons(cairo_t *cr, struct deco *d, int h, int dark)
{
	int cw = cell_width(d);
	double a = MAX(4.0, theme.button * 0.42);	/* polovina velikosti znaku */
	for (int slot = 0; slot < 3; slot++) {
		int part = slot_part(slot);
		double cx = button_cx(d, slot), cy = h / 2.0;
		uint32_t fg = theme.text[dark][d->active || d->hover];
		if (d->hover == part) {
			/* podklad jen uvnitr tvaru zahlavi (zaobleny roh); orez jen tady, globalni meni vyhlazeni nazvu */
			cairo_save(cr);
			title_path(cr, d->width, h, d->square ? 0 : theme.radius);
			cairo_clip(cr);
			set_color(cr, part == LUXCOMP_PART_CLOSE ? theme.close : dark ? 0x26ffffff : 0x1a000000);
			cairo_rectangle(cr, cx - cw / 2.0, 0, cw, h);
			cairo_fill(cr);
			cairo_restore(cr);
			if (part == LUXCOMP_PART_CLOSE) {
				fg = 0xffffffff;
			}
		}
		set_color(cr, fg);
		cairo_set_line_width(cr, 1.1);
		cairo_set_line_cap(cr, CAIRO_LINE_CAP_BUTT);
		if (part == LUXCOMP_PART_CLOSE) {
			cairo_move_to(cr, cx - a, cy - a);
			cairo_line_to(cr, cx + a, cy + a);
			cairo_move_to(cr, cx + a, cy - a);
			cairo_line_to(cr, cx - a, cy + a);
		} else if (part == LUXCOMP_PART_MINIMIZE) {
			cairo_move_to(cr, cx - a, cy + 0.5);
			cairo_line_to(cr, cx + a, cy + 0.5);
		} else if (d->square) {
			/* obnovit: dva prekryte ctverce */
			double b = a * 0.8, o = a * 0.35;
			cairo_rectangle(cr, cx - b - o + 0.5, cy - b + o + 0.5, 2 * b, 2 * b);
			cairo_move_to(cr, cx - b + o + 0.5, cy - b - o + 0.5);
			cairo_line_to(cr, cx + b + o + 0.5, cy - b - o + 0.5);
			cairo_line_to(cr, cx + b + o + 0.5, cy + b - o + 0.5);
		} else {
			cairo_rectangle(cr, cx - a + 0.5, cy - a + 0.5, 2 * a - 1, 2 * a - 1);
		}
		cairo_stroke(cr);
	}
}

/* Kresli se v pixelech vystupu (meritko), scena buffer zmensi na logickou velikost */
static struct wlr_buffer *
render(struct deco *d)
{
	int w = d->width, h = title_height(d), r = d->square ? 0 : theme.radius;
	/* d->scale = meritko x 120 (jako wp-fractional-scale): pri 1,25 buffer 1,25x, scena ho na tom monitoru
	 * nezmensuje ani nezvetsuje */
	int bw = MAX(1, (int)lround(w * d->scale / 120.0)), bh = MAX(1, (int)lround(h * d->scale / 120.0));
	cairo_surface_t *surface;
	struct wlr_buffer *buffer = cairo_buffer_create(bw, bh, &surface);
	if (!buffer) {
		return NULL;
	}
	cairo_t *cr = cairo_create(surface);
	cairo_scale(cr, (double)bw / w, (double)bh / h);

	title_path(cr, w, h, r);
	set_color(cr, bar_color(d));
	cairo_fill(cr);
	if (theme.separator >> 24) {
		set_color(cr, theme.separator);
		cairo_rectangle(cr, 0, h - 1, w, 1);
		cairo_fill(cr);
	}

	int dark = ink(d);
	if (theme.style) {
		draw_icon_buttons(cr, d, h, dark);
	}
	/* neaktivni okno: tlumeny semafor s krouzkem (viditelny i na bilem), pri najeti na skupinu
	 * barvy a znaky na vsech trech jako v macOS */
	uint32_t colors[3] = { theme.close, theme.minimize, theme.maximize };
	for (int slot = 0; slot < 3 && !theme.style; slot++) {
		int part = slot_part(slot), i = part - LUXCOMP_PART_CLOSE;
		double cx = button_cx(d, slot), cy = h / 2.0, rr = theme.button / 2.0;
		if (d->active || d->hover) {
			set_color(cr, colors[i]);
			cairo_arc(cr, cx, cy, rr, 0, 2 * M_PI);
			cairo_fill(cr);
		} else {
			set_color(cr, theme.button_inactive[dark]);
			cairo_arc(cr, cx, cy, rr, 0, 2 * M_PI);
			cairo_fill(cr);
			set_color(cr, theme.ring[dark]);
			cairo_set_line_width(cr, 1);
			cairo_arc(cr, cx, cy, rr - 0.5, 0, 2 * M_PI);
			cairo_stroke(cr);
		}
		if (d->hover) {
			draw_glyph(cr, part, cx, cy);
		}
	}

	/* nazev uprostred: stejne misto na obou stranach, jako by tlacitka byla na obou */
	int reserved = buttons_span(d) + theme.spacing;
	const char *badge = d->view->badge;
	if (badge && w > 2 * reserved) {
		reserved = MAX(reserved, draw_badge(cr, d, badge, w, h) + theme.spacing);
	}
	if (d->title && *d->title) {
		int max_w = w - 2 * reserved;
		if (max_w > 20) {
			PangoLayout *layout = title_layout(cr, d->title, 0);
			pango_layout_set_width(layout, max_w * PANGO_SCALE);
			int tw, th;
			pango_layout_get_pixel_size(layout, &tw, &th);
			set_color(cr, theme.text[dark][d->active]);
			cairo_move_to(cr, (w - tw) / 2, (h - th) / 2);
			pango_cairo_show_layout(cr, layout);
			g_object_unref(layout);
		}
	}
	cairo_destroy(cr);
	cairo_surface_flush(surface);
	return buffer;
}

static void
redraw(struct deco *d)
{
	if (d->width <= 0) {
		show_buffer(d->node, &d->held[0], NULL);
		return;
	}
	struct wlr_buffer *b = render(d);
	show_buffer(d->node, &d->held[0], b);
	wlr_buffer_drop(b);
	int h = title_height(d);
	wlr_scene_buffer_set_dest_size(d->node, d->width, h);
	wlr_scene_node_set_position(&d->node->node, 0, -h);
	/* nepruhledna cast zahlavi: scena pod ni nekresli (stin, okna pod oknem) */
	pixman_region32_t opaque;
	int r = d->square ? 0 : theme.radius;
	pixman_region32_init_rect(&opaque, 0, r, d->width, (bar_color(d) >> 24) == 0xff ? h - r : 0);
	wlr_scene_buffer_set_opaque_region(d->node, &opaque);
	pixman_region32_fini(&opaque);
}

/* ---- zaoblene dolni rohy ---- */

static struct wlr_box
geometry(struct view *v)
{
	if (v->toplevel) {
		return v->toplevel->base->geometry;
	}
	return (struct wlr_box){ 0, 0, view_width(v), view_height(v) };
}

/* Strom korenoveho povrchu; wlr_scene_xdg_surface ma jako prvniho potomka strom povrchu, za nim
 * jsou nase popupy */
static struct wlr_scene_tree *
content_tree(struct view *v)
{
	if (!v->surface_tree || v->xsurface) {
		return v->surface_tree;
	}
	struct wlr_scene_node *first = wl_container_of(v->surface_tree->children.next, first, link);
	return wlr_scene_tree_from_node(first);
}

struct corner_list {
	struct wlr_box box;		/* roh v souradnicich korenoveho povrchu */
	struct corner_src src[CORNER_SURFACES];
	int n;
	bool overflow;
};

static void
corner_collect(struct wlr_surface *s, int sx, int sy, void *data)
{
	struct corner_list *c = data;
	struct wlr_box sb = { sx, sy, s->current.width, s->current.height }, hit;
	if (!wlr_surface_has_buffer(s) || !wlr_box_intersection(&hit, &sb, &c->box)) {
		return;
	}
	if (c->n == CORNER_SURFACES) {
		c->overflow = true;
		return;
	}
	c->src[c->n++] = (struct corner_src){ s, s->current.seq, sx, sy };
}

/* Zmenilo se neco pod rohem? Poskozeni povrchu plati jen pro jeho posledni commit: preskoceny commit = cist znovu */
static bool
corner_changed(struct deco *d, int i, struct corner_list *c)
{
	if (c->n != d->n_src[i]) {
		return true;
	}
	for (int k = 0; k < c->n; k++) {
		struct corner_src *was = &d->src[i][k], *now = &c->src[k];
		if (was->surface != now->surface || was->x != now->x || was->y != now->y) {
			return true;
		}
		if (now->seq == was->seq) {
			continue;
		}
		if (now->seq != was->seq + 1) {
			return true;
		}
		pixman_region32_t damage;
		pixman_region32_init(&damage);
		wlr_surface_get_effective_damage(now->surface, &damage);
		pixman_box32_t box = { c->box.x - now->x, c->box.y - now->y,
			c->box.x - now->x + c->box.width, c->box.y - now->y + c->box.height };
		bool hit = pixman_region32_contains_rectangle(&damage, &box) != PIXMAN_REGION_OUT;
		pixman_region32_fini(&damage);
		if (hit) {
			return true;
		}
	}
	return false;
}

/* Kopie rohu klienta (n x n px pri meritku bufferu f) slozena ze vsech jeho povrchu v rohu (Firefox kresli
 * obsah do podpovrchu, koren je tam pruhledny) s vyhlazenou maskou ctvrtkruhu; i = 0 levy, 1 pravy */
/* Pixely z textury klienta (ARGB8888, src_box v pixelech textury). Nikdy necteme primo texturu klienta:
 * u dmabuf (okno kreslene na jine grafice, napr. NVIDIA u notebooku s AMD) by ji ovladac mapoval do pameti
 * procesoru a kdyz vyrobce bufferu pamet mezitim odebere (probuzeni nebo prepnuti grafiky), cteni skonci
 * SIGBUS a s nim cely kompozitor. Proto nejdriv kopie na GPU do vlastniho maleho bufferu (LINEAR, alokator
 * kompozitoru) a cte se az ten. Bez bufferu nebo pruchodu = false (volajici se bez vzorku obejde). */
static bool
read_client_pixels(struct wlr_surface *s, struct wlr_texture *tex, struct wlr_box box, uint32_t *data)
{
	if (!comp.allocator || box.width <= 0 || box.height <= 0) {
		return false;
	}
	uint64_t linear[] = { DRM_FORMAT_MOD_LINEAR };
	struct wlr_drm_format fmt = { .format = DRM_FORMAT_ARGB8888, .len = 1, .capacity = 1, .modifiers = linear };
	struct wlr_buffer *own = wlr_allocator_create_buffer(comp.allocator, box.width, box.height, &fmt);
	if (!own) {
		return false;
	}
	bool ok = false;
	struct wlr_render_pass *pass = wlr_renderer_begin_buffer_pass(comp.renderer, own, NULL);
	if (pass) {
		/* explicitni synchronizace: nedokresleny buffer by dal spatnou barvu zahlavi a rohu */
		struct wlr_linux_drm_syncobj_surface_v1_state *sync = wlr_linux_drm_syncobj_v1_get_surface_state(s);
		wlr_render_pass_add_texture(pass, &(struct wlr_render_texture_options){
			.texture = tex,
			.wait_timeline = sync ? sync->acquire_timeline : NULL,
			.wait_point = sync ? sync->acquire_point : 0,
			.src_box = { box.x, box.y, box.width, box.height },
			.dst_box = { 0, 0, box.width, box.height },
			.filter_mode = WLR_SCALE_FILTER_NEAREST,
			.blend_mode = WLR_RENDER_BLEND_MODE_NONE,
		});
		ok = wlr_render_pass_submit(pass);
	}
	if (ok) {
		struct wlr_texture *copy = wlr_texture_from_buffer(comp.renderer, own);
		ok = copy && wlr_texture_read_pixels(copy, &(struct wlr_texture_read_pixels_options){
			.data = data, .format = DRM_FORMAT_ARGB8888, .stride = box.width * 4,
			.src_box = { 0, 0, box.width, box.height } });
		if (copy) {
			wlr_texture_destroy(copy);
		}
	}
	wlr_buffer_drop(own);
	return ok;
}

static bool
corner_read(struct deco *d, int i, struct corner_list *c, double f, int n)
{
	cairo_surface_t *img;
	struct wlr_buffer *buffer = cairo_buffer_create(n, n, &img);
	if (!buffer) {
		return false;
	}
	cairo_surface_flush(img);
	uint8_t *px = cairo_image_surface_get_data(img);
	int stride = cairo_image_surface_get_stride(img);
	pixman_image_t *dst = pixman_image_create_bits_no_clear(PIXMAN_a8r8g8b8, n, n, (uint32_t *)px, stride);
	uint32_t *tmp = malloc((size_t)n * n * 4);
	if (!dst || !tmp) {
		if (dst) {
			pixman_image_unref(dst);
		}
		free(tmp);
		wlr_buffer_drop(buffer);
		return false;
	}
	bool ok = true;
	for (int k = 0; ok && k < c->n; k++) {
		struct wlr_surface *s = c->src[k].surface;
		struct wlr_texture *tex = wlr_surface_get_texture(s);
		struct wlr_fbox src;
		wlr_surface_get_buffer_source_box(s, &src);
		/* podpovrch v jinem meritku nebo otoceny by se musel prevzorkovat: rohy radeji ostre */
		if (!tex || s->current.transform != WL_OUTPUT_TRANSFORM_NORMAL
				|| fabs(src.width / s->current.width - f) > 0.01
				|| fabs(src.height / s->current.height - f) > 0.01) {
			ok = false;
			break;
		}
		int x0 = lround(src.x + (c->box.x - c->src[k].x) * f), y0 = lround(src.y + (c->box.y - c->src[k].y) * f);
		struct wlr_box want = { x0, y0, n, n }, hit,
			valid = { lround(src.x), lround(src.y), lround(src.width), lround(src.height) },
			whole = { 0, 0, tex->width, tex->height };
		if (!wlr_box_intersection(&valid, &valid, &whole) || !wlr_box_intersection(&hit, &want, &valid)) {
			continue;
		}
		ok = read_client_pixels(s, tex, hit, tmp);
		if (!ok) {
			break;
		}
		/* format bez alfy (XRGB) nese v alfe cokoli: nepruhledna oblast povrchu je nepruhledna */
		for (int y = 0; y < hit.height; y++) {
			for (int x = 0; x < hit.width; x++) {
				int lx = (int)floor((hit.x + x + 0.5 - src.x) / f), ly = (int)floor((hit.y + y + 0.5 - src.y) / f);
				if (pixman_region32_contains_point(&s->opaque_region, lx, ly, NULL)) {
					tmp[y * hit.width + x] |= 0xff000000;
				}
			}
		}
		pixman_image_t *part = pixman_image_create_bits_no_clear(PIXMAN_a8r8g8b8, hit.width, hit.height, tmp,
			hit.width * 4);
		pixman_image_composite32(PIXMAN_OP_OVER, part, NULL, dst, 0, 0, 0, 0, hit.x - x0, hit.y - y0,
			hit.width, hit.height);
		pixman_image_unref(part);
	}
	free(tmp);
	pixman_image_unref(dst);
	if (ok) {
		double cx = i ? 0 : n;	/* stred kruhu = vnitrni horni roh dlazdice */
		for (int py = 0; py < n; py++) {
			for (int qx = 0; qx < n; qx++) {
				double a = n + 0.5 - hypot(qx + 0.5 - cx, py + 0.5);
				if (a >= 1) {
					continue;
				}
				uint8_t *p = px + py * stride + qx * 4;
				for (int ch = 0; ch < 4; ch++) {
					p[ch] = a <= 0 ? 0 : p[ch] * a;
				}
			}
		}
		cairo_surface_mark_dirty(img);
		show_buffer(d->corner[i], &d->held[1 + i], buffer);
	}
	wlr_buffer_drop(buffer);
	return ok;
}

static void
corners_off(struct deco *d)
{
	struct wlr_scene_tree *content = content_tree(d->view);
	if (content) {
		wlr_scene_subsurface_tree_set_clip(&content->node, NULL);
	}
	if (d->strip) {
		wlr_scene_node_set_enabled(&d->strip->node, false);
	}
	wlr_scene_node_set_enabled(&d->corner[0]->node, false);
	wlr_scene_node_set_enabled(&d->corner[1]->node, false);
	d->rounded = false;
	d->corner_px = 0;
	d->n_src[0] = d->n_src[1] = 0;
}

/* Klient kresli az k okraji okna, kompozitor mu dolni rohy zaobli. Pixely rohu se ctou jen kdyz
 * je klient v rozich zmenil (poskozeni povrchu), u terminalu tedy skoro nikdy. Vola se pri commitu
 * korene i pred kazdym snimkem (podpovrch s desync se meni bez commitu korene). Pri neobvyklem
 * povrchu (rotace, podpovrchy v jinem meritku) nebo kdyz texturu nejde cist, zustanou rohy ostre. */
static void
corners_update(struct deco *d)
{
	struct view *v = d->view;
	struct wlr_scene_tree *content = content_tree(v);
	struct wlr_surface *s = content ? view_surface(v) : NULL;
	struct wlr_texture *tex = s ? wlr_surface_get_texture(s) : NULL;
	struct wlr_box g = geometry(v);
	int r = theme.radius;
	if (d->strip && d->strip_surface != s) {
		wlr_scene_node_destroy(&d->strip->node);
	}
	if (d->square || d->widget_radius > 0 || !tex || r <= 0 || g.width < 2 * r || g.height < 2 * r
			|| s->current.transform != WL_OUTPUT_TRANSFORM_NORMAL) {
		if (d->rounded) {
			corners_off(d);
		}
		return;
	}
	struct wlr_fbox src;
	wlr_surface_get_buffer_source_box(s, &src);
	double f = src.width / s->current.width;
	if (!isfinite(f) || f <= 0 || f > 8.0 || r * f > 2048) {
		if (d->rounded) {
			corners_off(d);
		}
		return;
	}
	int n = lround(r * f);
	if (n <= 0 || n > 2048) {
		if (d->rounded) {
			corners_off(d);
		}
		return;
	}
	bool moved = !d->rounded || !d->strip || n != d->corner_px
		|| !wlr_box_equal(&g, &d->corner_geo);
	for (int i = 0; i < 2; i++) {
		struct corner_list c = { .box = { g.x + (i ? g.width - r : 0), g.y + g.height - r, r, r } };
		wlr_surface_for_each_surface(s, corner_collect, &c);
		if (c.overflow || c.n == 0) {
			if (d->rounded) {
				corners_off(d);
			}
			return;
		}
		if ((moved || corner_changed(d, i, &c)) && !corner_read(d, i, &c, f, n)) {
			corners_off(d);
			return;
		}
		memcpy(d->src[i], c.src, sizeof(c.src));
		d->n_src[i] = c.n;
	}
	if (!moved) {
		return;
	}

	if (!d->strip) {
		d->strip = wlr_scene_subsurface_tree_create(v->body, s);
		d->strip_surface = s;
		tree_track(&d->strip);
		wlr_scene_node_place_below(&d->strip->node, &v->surface_tree->node);
	}
	wlr_scene_node_set_enabled(&d->strip->node, true);
	wlr_scene_node_set_position(&d->strip->node, -g.x, -g.y);
	wlr_scene_subsurface_tree_set_clip(&d->strip->node, &(struct wlr_box){
		g.x + r, g.y + g.height - r, g.width - 2 * r, r });
	wlr_scene_subsurface_tree_set_clip(&content->node, &(struct wlr_box){
		g.x, g.y, g.width, g.height - r });
	for (int i = 0; i < 2; i++) {
		wlr_scene_node_set_enabled(&d->corner[i]->node, true);
		wlr_scene_buffer_set_dest_size(d->corner[i], r, r);
		wlr_scene_node_set_position(&d->corner[i]->node, i ? g.width - r : 0, g.height - r);
	}
	d->corner_geo = g;
	d->corner_px = n;
	d->rounded = true;
}

/* ---- barva zahlavi podle klienta ---- */

#define SAMPLE_POINTS 5
#define SAMPLE_GAP_MS 200

static int64_t
now_ms(void)
{
	struct timespec ts;
	clock_gettime(CLOCK_MONOTONIC, &ts);
	return ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

/* Horni radek obsahu: pet bodu pres sirku. Jednobarevny a neutralni = barva zahlavi; pruhledny nebo
 * barevny (obrazek, znacka aplikace) = svetle nebo tmave zahlavi podle jasu; ruznobarevny = nezname. */
static uint32_t
sample_client(struct deco *d, struct wlr_texture *tex, struct wlr_surface *s, struct wlr_box g)
{
	double f = (double)tex->width / s->current.width;
	int y = lround(g.y * f), x0 = lround(g.x * f), n = lround(g.width * f);
	if (n < SAMPLE_POINTS || x0 < 0 || y < 0 || x0 + n > (int)tex->width || y >= (int)tex->height) {
		return 0;
	}
	uint32_t *row = malloc(n * 4);
	bool ok = read_client_pixels(s, tex, (struct wlr_box){ x0, y, n, 1 }, row);
	/* nepravidelne rozestupy: pravidelny vzor (pruhy, mrizka) nesmi vyjit jako jedna barva */
	static const int at[SAMPLE_POINTS] = { 7, 23, 51, 68, 89 };
	uint32_t px[SAMPLE_POINTS];
	for (int i = 0; ok && i < SAMPLE_POINTS; i++) {
		px[i] = row[at[i] * n / 100];
	}
	free(row);
	if (!ok) {
		return 0;
	}
	int lo[4] = { 255, 255, 255, 255 }, hi[4] = { 0 };
	for (int i = 0; i < SAMPLE_POINTS; i++) {
		for (int c = 0; c < 4; c++) {
			int v = px[i] >> (8 * c) & 0xff;
			lo[c] = MIN(lo[c], v);
			hi[c] = MAX(hi[c], v);
		}
	}
	for (int c = 0; c < 4; c++) {
		if (hi[c] - lo[c] > 4) {
			return 0;
		}
	}
	/* pixely jsou premultiplikovane */
	uint32_t a = px[0] >> 24, rgb[3];
	if (a == 0) {
		return 0;
	}
	for (int c = 0; c < 3; c++) {
		rgb[c] = MIN(255u, (px[0] >> (16 - 8 * c) & 0xff) * 255 / a);
	}
	uint32_t color = 0xff000000 | rgb[0] << 16 | rgb[1] << 8 | rgb[2];
	int chroma = MAX(rgb[0], MAX(rgb[1], rgb[2])) - MIN(rgb[0], MIN(rgb[1], rgb[2]));
	if (a < 250 || chroma > 24) {
		return luminance(color) < 0.5 ? theme.bg_dark : theme.bg_light;
	}
	return color;
}

static void
sample_update(struct deco *d, bool force)
{
	struct view *v = d->view;
	struct wlr_scene_tree *content = content_tree(v);
	struct wlr_surface *s = content ? view_surface(v) : NULL;
	struct wlr_texture *tex = s ? wlr_surface_get_texture(s) : NULL;
	if (!tex || s->current.viewport.has_src || s->current.transform != WL_OUTPUT_TRANSFORM_NORMAL) {
		return;
	}
	struct wlr_box g = geometry(v);
	if (!force && wlr_box_equal(&g, &d->sampled_geo)) {
		/* jen kdyz se horni radek zmenil (prepnuti tmaveho rezimu), video nahore nevycerpa GPU */
		if (s->current.seq == d->sample_seq) {
			return;
		}
		d->sample_seq = s->current.seq;
		pixman_region32_t damage;
		pixman_region32_init(&damage);
		wlr_surface_get_effective_damage(s, &damage);
		pixman_box32_t top = { g.x, g.y, g.x + g.width, g.y + 1 };
		bool hit = pixman_region32_contains_rectangle(&damage, &top) != PIXMAN_REGION_OUT;
		pixman_region32_fini(&damage);
		if (!hit) {
			return;
		}
		int64_t wait = d->sampled_ms + SAMPLE_GAP_MS - now_ms();
		if (wait > 0) {
			wl_event_source_timer_update(d->sample_timer, wait);
			return;
		}
	}
	d->sampled_geo = g;
	d->sampled_ms = now_ms();
	d->sample_seq = s->current.seq;
	uint32_t color = sample_client(d, tex, s, g);
	if (color != d->client_bg) {
		d->client_bg = color;
		d->width = -1;	/* prekreslit */
	}
}

static int
sample_later(void *data)
{
	struct deco *d = data;
	if (d->ssd) {
		sample_update(d, true);
		deco_update(d);
	}
	return 0;
}

/* ---- zivotni cyklus ---- */

struct deco *
deco_create(struct view *view)
{
	struct deco *d = calloc(1, sizeof(*d));
	d->view = view;
	d->node = wlr_scene_buffer_create(view->tree, NULL);
	for (int i = 0; i < 2; i++) {
		d->corner[i] = wlr_scene_buffer_create(view->body, NULL);
		wlr_scene_node_lower_to_bottom(&d->corner[i]->node);
		wlr_scene_node_set_enabled(&d->corner[i]->node, false);
	}
	/* poradi zdola: stin, obrys, okno */
	d->outline = shadow_create(view->tree);
	d->shadow = shadow_create(view->tree);
	d->sample_timer = wl_event_loop_add_timer(comp.loop, sample_later, d);
	d->ssd = view->decorated;
	d->width = -1;
	deco_update(d);
	return d;
}

void
deco_set_ssd(struct deco *d, bool on)
{
	if (d->ssd != on) {
		d->ssd = on;
		d->width = -1;
		deco_update(d);
	}
}

void
deco_destroy(struct deco *d)
{
	if (hovered == d) {
		hovered = NULL;
	}
	if (d->rounded) {
		corners_off(d);
	}
	if (d->strip) {
		wlr_scene_node_destroy(&d->strip->node);
	}
	wlr_scene_node_destroy(&d->corner[0]->node);
	wlr_scene_node_destroy(&d->corner[1]->node);
	shadow_destroy(d->shadow);
	shadow_destroy(d->outline);
	wl_event_source_remove(d->sample_timer);
	wlr_scene_node_destroy(&d->node->node);
	for (int i = 0; i < 3; i++) {
		if (d->held[i]) {
			wlr_buffer_unlock(d->held[i]);
		}
	}
	free(d->title);
	free(d);
}

/* Meritko x 120, ve kterem se kresli zahlavi: monitor, na kterem je vetsi cast okna (i zlomkove 1,25 - zahlavi
 * je tam ostre); okno mimo monitory nejvetsi meritko. Na druhem monitoru jineho meritka ho scena zmensi. */
static int
title_scale(struct deco *d)
{
	struct view *v = d->view;
	double max = 1, best_scale = 0;
	int64_t best = 0;
	int t = deco_height(d);
	struct wlr_box frame = { v->x, v->y - t, view_width(v), view_height(v) + t };
	struct output *o;
	wl_list_for_each(o, &comp.outputs, link) {
		if (!o->wlr_output->enabled) {
			continue;
		}
		max = MAX(max, o->wlr_output->scale);
		struct wlr_box box, cut;
		wlr_output_layout_get_box(comp.layout, o->wlr_output, &box);
		if (wlr_box_intersection(&cut, &box, &frame) && (int64_t)cut.width * cut.height > best) {
			best = (int64_t)cut.width * cut.height;
			best_scale = o->wlr_output->scale;
		}
	}
	return lround((best_scale > 0 ? best_scale : max) * 120);
}

/* Okno se presunulo: na monitoru jineho meritka prekreslit zahlavi */
void
deco_moved(struct deco *d)
{
	if (d->width > 0 && title_scale(d) != d->scale) {
		deco_update(d);
	}
}

/* Prekresli jen kdyz se zmenilo, co je videt (commit chodi kazdy snimek klienta) */
void
deco_update(struct deco *d)
{
	struct view *v = d->view;
	int64_t id = v->id;
	bool fullscreen = luxcomp_view_get(id, LUXCOMP_VIEW_FULLSCREEN);
	wlr_scene_node_set_enabled(&d->node->node, d->ssd && !fullscreen);
	int width = view_width(v), height = view_height(v), scale = title_scale(d);
	bool active = comp.focused == v;
	bool square = fullscreen || luxcomp_view_get(id, LUXCOMP_VIEW_MAXIMIZED);
	/* Sklo pres cele okno s vlastni dekoraci ma roh podle materialu klienta. */
	struct wlr_box box = v->material_box;
	bool full_glass = !d->ssd && v->material_name[0] && box.x <= 0 && box.y <= 0
		&& box.x + box.width >= width && box.y + box.height >= height;
	int widget_radius = full_glass && !strcmp(v->material_name, "widget")
		? blur_material_radius(v->material_name) : 0;
	const char *title = luxcomp_view_title(id) ? luxcomp_view_title(id) : "";
	bool same = width == d->width && height == d->height && active == d->active
		&& square == d->square && scale == d->scale && v->compact == d->compact
		&& widget_radius == d->widget_radius;
	d->square = square;
	d->widget_radius = widget_radius;
	corners_update(d);
	/* material okna kopiruje tvar okna: dolni rohy jen kdyz je zaobluje kompozitor, horni zaobluje
	 * klient s vlastnim zahlavim */
	int radius = widget_radius > 0 ? widget_radius : theme.radius;
	int rounded = (d->rounded ? 12 : 0) | (!d->ssd && !square ? 3 : 0);
	if (widget_radius > 0 && !square) {
		rounded = 15; /* klient uz vykreslil vsechny ctyri rohy */
	}
	blur_view_update(v, radius, rounded);
	if (d->ssd) {
		sample_update(d, false);
		same = same && d->width == width;
	}
	if (same && d->title && !strcmp(title, d->title)) {
		return;
	}
	d->width = width;
	d->height = height;
	d->active = active;
	d->scale = scale;
	d->compact = v->compact;
	free(d->title);
	d->title = strdup(title);
	/* okno s vlastnim zahlavim (GTK headerbar): stin kolem geometrie okna (bez okraju pro stin
	 * klienta), zahlavi nekreslit */
	int t = 0;
	if (d->ssd) {
		redraw(d);
		t = title_height(d);
	}
	struct wlr_box frame = { 0, -t, width, height + t };
	int size = theme.shadow_size[active], offset = theme.shadow_offset[active];
	shadow_update(d->shadow, frame, square ? 0 : size, offset < 0 ? size / 4 : offset, radius,
		theme.shadow[active], (scale + 119) / 120, true);
	/* Klient muze mit jiny polomer nebo pruhledne rohy. Pevny obrys patri jen k serverove dekoraci. */
	shadow_update(d->outline, frame, d->ssd && !square ? 1 : 0, 0, theme.radius, theme.border, (scale + 119) / 120, false);
}

/* Pred snimkem: rohy oken, jejichz podpovrchy se zmenily bez commitu korene */
void
decos_frame(void)
{
	struct view *v;
	wl_list_for_each(v, &comp.views_list, link) {
		if (v->deco && v->deco->rounded && view_shown(v)) {
			corners_update(v->deco);
		}
	}
}

/* Roh je kopie pixelu, ne povrch: klik do nej patri povrchu okna pod rohem, jinak propadl na to, co je pod oknem */
bool
deco_corner_surface(struct deco *d, struct wlr_scene_node *node, double x, double y,
		struct wlr_surface **surface, double *sx, double *sy)
{
	if (!d->rounded || (node != &d->corner[0]->node && node != &d->corner[1]->node)) {
		return false;
	}
	int bx, by;
	wlr_scene_node_coords(&d->view->body->node, &bx, &by);
	struct wlr_surface *root = view_surface(d->view);
	double rx = x - bx + d->corner_geo.x, ry = y - by + d->corner_geo.y;
	*surface = wlr_surface_surface_at(root, rx, ry, sx, sy);
	if (!*surface) {
		*surface = root;
		*sx = rx;
		*sy = ry;
	}
	return true;
}

bool
deco_owns_node(struct deco *d, struct wlr_scene_node *node)
{
	return node == &d->node->node;
}

/* x, y relativne k levemu hornimu rohu obsahu okna (zahlavi ma y < 0) */
int
deco_part_at(struct deco *d, double x, double y)
{
	double cy = -title_height(d) / 2.0;
	for (int slot = 0; slot < 3; slot++) {
		double cx = button_cx(d, slot);
		if (theme.style) {
			/* tlacitko ve stylu Windows: cela vyska zahlavi */
			if (fabs(x - cx) <= cell_width(d) / 2.0 && y < 0 && y >= -title_height(d)) {
				return slot_part(slot);
			}
			continue;
		}
		/* zasahova plocha o pul mezery vetsi nez kolecko */
		double reach = (theme.button + theme.spacing) / 2.0;
		if (fabs(x - cx) <= reach && fabs(y - cy) <= reach) {
			return slot_part(slot);
		}
	}
	return LUXCOMP_PART_TITLE;
}

void
deco_hover(struct deco *d, int part)
{
	if (part < LUXCOMP_PART_CLOSE || part > LUXCOMP_PART_MAXIMIZE) {
		d = NULL;
		part = 0;
	}
	if (hovered && (hovered != d || hovered->hover != part)) {
		hovered->hover = 0;
		redraw(hovered);
	}
	hovered = d;
	if (d && d->hover != part) {
		d->hover = part;
		redraw(d);
	}
}

int
deco_height(struct deco *d)
{
	return title_height(d);
}

void
deco_redraw(struct deco *d)
{
	d->width = -1;
	deco_update(d);
}

static struct wl_event_source *redraw_idle;

static void
redraw_now(void *data)
{
	(void)data;
	redraw_idle = NULL;
	struct view *v;
	wl_list_for_each(v, &comp.views_list, link) {
		if (v->deco) {
			v->deco->width = -1;
			v->deco->corner_px = 0;	/* polomer se mohl zmenit */
			v->deco->sampled_geo = (struct wlr_box){ 0 };	/* i barvy zahlavi */
			deco_update(v->deco);
		}
	}
}

/* Prekresleni vsech zahlavi az po davce nastaveni: luxwm pri nacteni konfigurace nastavi desitky
 * vlastnosti motivu za sebou a kazda z nich prekreslovala vsechna okna (na slabsim PC zamrznuti) */
static void
redraw_all(void)
{
	if (redraw_idle) {
		return;
	}
	if (!comp.loop) {
		redraw_now(NULL);
		return;
	}
	redraw_idle = wl_event_loop_add_idle(comp.loop, redraw_now, NULL);
}

void
luxcomp_theme_set(int64_t prop, int64_t value)
{
	uint32_t c = value;
	/* stejna hodnota nic neprekresluje (nacteni konfigurace posila cely motiv znovu) */
	__typeof__(theme) before;
	memcpy(&before, &theme, sizeof(theme));
	switch (prop) {
	case LUXCOMP_THEME_TITLE_HEIGHT: theme.title_height[0] = value; break;
	case LUXCOMP_THEME_TITLE_HEIGHT_COMPACT: theme.title_height[1] = value; break;
	case LUXCOMP_THEME_BUTTON_INSET: theme.inset[0] = value; break;
	case LUXCOMP_THEME_BUTTON_INSET_COMPACT: theme.inset[1] = value; break;
	case LUXCOMP_THEME_CORNER_RADIUS: theme.radius = value; break;
	case LUXCOMP_THEME_BUTTON_SIZE: theme.button = value; break;
	case LUXCOMP_THEME_BUTTON_SPACING: theme.spacing = value; break;
	case LUXCOMP_THEME_BG_ACTIVE: theme.bg[1] = c; break;
	case LUXCOMP_THEME_BG_INACTIVE: theme.bg[0] = c; break;
	case LUXCOMP_THEME_BG_LIGHT: theme.bg_light = c; break;
	case LUXCOMP_THEME_BG_DARK: theme.bg_dark = c; break;
	case LUXCOMP_THEME_TEXT_ACTIVE: theme.text[0][1] = c; break;
	case LUXCOMP_THEME_TEXT_INACTIVE: theme.text[0][0] = c; break;
	case LUXCOMP_THEME_DARK_TEXT_ACTIVE: theme.text[1][1] = c; break;
	case LUXCOMP_THEME_DARK_TEXT_INACTIVE: theme.text[1][0] = c; break;
	case LUXCOMP_THEME_CLOSE: theme.close = c; break;
	case LUXCOMP_THEME_MINIMIZE: theme.minimize = c; break;
	case LUXCOMP_THEME_MAXIMIZE: theme.maximize = c; break;
	case LUXCOMP_THEME_BUTTON_INACTIVE: theme.button_inactive[0] = c; break;
	case LUXCOMP_THEME_DARK_BUTTON_INACTIVE: theme.button_inactive[1] = c; break;
	case LUXCOMP_THEME_BUTTON_RING: theme.ring[0] = c; break;
	case LUXCOMP_THEME_DARK_BUTTON_RING: theme.ring[1] = c; break;
	case LUXCOMP_THEME_ACCENT: theme.accent = c; break;
	case LUXCOMP_THEME_BORDER: theme.border = c; break;
	case LUXCOMP_THEME_SEPARATOR: theme.separator = c; break;
	case LUXCOMP_THEME_GLYPH: theme.glyph = c; break;
	case LUXCOMP_THEME_SHADOW_ACTIVE: theme.shadow[1] = c; break;
	case LUXCOMP_THEME_SHADOW_INACTIVE: theme.shadow[0] = c; break;
	case LUXCOMP_THEME_SHADOW_ACTIVE_SIZE: theme.shadow_size[1] = value; break;
	case LUXCOMP_THEME_SHADOW_INACTIVE_SIZE: theme.shadow_size[0] = value; break;
	case LUXCOMP_THEME_SHADOW_ACTIVE_OFFSET: theme.shadow_offset[1] = value; break;
	case LUXCOMP_THEME_SHADOW_INACTIVE_OFFSET: theme.shadow_offset[0] = value; break;
	case LUXCOMP_THEME_BUTTON_SIDE: theme.side = value != 0; break;
	case LUXCOMP_THEME_BUTTON_STYLE: theme.style = value != 0; break;
	default: return;
	}
	if (memcmp(&before, &theme, sizeof(theme)) != 0) {
		redraw_all();
	}
}

void
luxcomp_theme_set_font(const char *font)
{
	const char *now = theme.font ? theme.font : "";
	if (strcmp(now, font ? font : "") == 0) {
		return;
	}
	free(theme.font);
	theme.font = font && *font ? strdup(font) : NULL;
	redraw_all();
}
