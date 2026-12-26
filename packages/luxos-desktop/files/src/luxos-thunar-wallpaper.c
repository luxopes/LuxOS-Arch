/*
 * LuxOS - "Set as wallpaper" in the menu of Thunar.
 *
 * The wallpaper plugin of Thunar works only in XFCE and GNOME, in LuxOS its entry does nothing. This plugin gives it
 * another function for the menu, which sets the wallpaper by luxos-appearance, like Settings do.
 */
#include <glib/gi18n.h>
#include <thunarx/thunarx.h>

static const char *mime_types[] = {"image/jpeg", "image/png", "image/webp", "image/svg+xml",
                                   "video/mp4", "video/webm", "video/x-matroska", "video/quicktime"};

static void set_wallpaper(ThunarxMenuItem *item, gpointer data)
{
    GFile *file = g_object_get_data(G_OBJECT(item), "file");
    char *path = g_file_get_path(file);
    char *command[] = {"luxos-appearance", "wallpaper", path, NULL};
    GError *error = NULL;

    if (!g_spawn_async(NULL, command, NULL, G_SPAWN_SEARCH_PATH, NULL, NULL, NULL, &error)) {
        g_warning("Failed to set the wallpaper: %s", error->message);
        g_error_free(error);
    }
    g_free(path);
}

static gboolean is_wallpaper(ThunarxFileInfo *info)
{
    for (guint i = 0; i < G_N_ELEMENTS(mime_types); i++)
        if (thunarx_file_info_has_mime_type(info, mime_types[i]))
            return TRUE;
    return FALSE;
}

static GList *file_menu_items(ThunarxMenuProvider *provider, GtkWidget *window, GList *files)
{
    ThunarxMenuItem *item;
    GFile *file;

    if (!files || files->next || !is_wallpaper(files->data))
        return NULL;
    file = thunarx_file_info_get_location(files->data);
    if (!g_file_is_native(file)) {
        g_object_unref(file);
        return NULL;
    }
    item = thunarx_menu_item_new("LuxOS::set-wallpaper", g_dgettext("thunar", "Set as wallpaper"), NULL,
                                 "preferences-desktop-wallpaper");
    g_object_set_data_full(G_OBJECT(item), "file", file, g_object_unref);
    g_signal_connect(item, "activate", G_CALLBACK(set_wallpaper), NULL);
    return g_list_append(NULL, item);
}

/* All plugins are loaded when Thunar asks for the types, so the one with the entry is found here. */
G_MODULE_EXPORT void thunar_extension_list_types(const GType **types, gint *count)
{
    GType wallpaper_plugin = g_type_from_name("TwpProvider");
    ThunarxMenuProviderIface *menu;

    *count = 0;
    if (!wallpaper_plugin)
        return;
    menu = g_type_interface_peek(g_type_class_ref(wallpaper_plugin), THUNARX_TYPE_MENU_PROVIDER);
    menu->get_file_menu_items = file_menu_items;
}

G_MODULE_EXPORT void thunar_extension_initialize(ThunarxProviderPlugin *plugin)
{
    /* The entry keeps calling this plugin, so it must not be unloaded. */
    thunarx_provider_plugin_set_resident(plugin, TRUE);
}

G_MODULE_EXPORT void thunar_extension_shutdown(void)
{
}
