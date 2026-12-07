/*
 * The Falken browser's WebKit web extension (WPE WebKit 2.0 web process extension API).
 *
 * cog loads it in each page's process (--web-extensions-dir). For each page it listens on a Unix socket,
 * $XDG_RUNTIME_DIR/falken/browser/<tab>.<process>.<page>.sock, in a folder only this user can enter (0700, checked
 * before use; the boxes never see it). Each connection carries requests, one JSON object per line, and gets one
 * JSON line back for each. The requests are answered by reader.js, run in an isolated script world: the page's own
 * scripts cannot see it, call it or change what it uses. The fields it refuses, and that it never reads the value
 * of, are decided by policy.c (tested on the build machine). Only a peer of this same user is answered.
 *
 * <tab> is FALKEN_BROWSER_TAB, which the Falken application sets when it starts cog for a tab.
 */
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

#include <gio/gio.h>
#include <gio/gunixsocketaddress.h>
#include <jsc/jsc.h>
#include <wpe/webkit-web-process-extension.h>

#include "policy.h"
#include "reader.h"

typedef struct {
    WebKitWebPage *page;  /* weak */
    WebKitFrame *frame;   /* weak: the page's main frame, as its last document set it up */
    GSocketService *service;
    char *path;
} PageSocket;

typedef struct {
    PageSocket *owner;
    GSocketConnection *connection;
    GDataInputStream *in;
} Client;

static WebKitScriptWorld *s_world;
static GHashTable *s_pages; /* WebKitWebPage -> PageSocket */
static GList *s_paths; /* sockets to take away when the process ends */

static void remove_sockets(void)
{
    for (GList *l = s_paths; l; l = l->next)
        unlink(l->data);
}

/* --- The script world ------------------------------------------------------------------------- */

static gboolean js_sensitive(const char *type, const char *ac, const char *name, const char *id,
                             const char *placeholder, const char *label, gpointer user_data)
{
    (void) user_data;
    return falken_sensitive(type, ac, name, id, placeholder, label) ? TRUE : FALSE;
}

static gboolean js_card(const char *type, const char *ac, const char *name, const char *id,
                        const char *placeholder, const char *label, gpointer user_data)
{
    (void) user_data;
    return falken_card(type, ac, name, id, placeholder, label) ? TRUE : FALSE;
}

/* The reader in this frame's isolated world, put there if the document does not have it yet. */
static JSCContext *reader_context(WebKitFrame *frame)
{
    JSCContext *ctx = webkit_frame_get_js_context_for_script_world(frame, s_world);
    if (!ctx)
        return NULL;
    g_autoptr(JSCValue) there = jsc_context_evaluate(ctx, "typeof globalThis.__falken", -1);
    g_autofree char *kind = there ? jsc_value_to_string(there) : NULL;
    if (g_strcmp0(kind, "object") != 0) {
        GType six[6] = {G_TYPE_STRING, G_TYPE_STRING, G_TYPE_STRING, G_TYPE_STRING, G_TYPE_STRING, G_TYPE_STRING};
        g_autoptr(JSCValue) f1 = jsc_value_new_functionv(ctx, "__falkenSensitive", G_CALLBACK(js_sensitive), NULL,
                                                         NULL, G_TYPE_BOOLEAN, 6, six);
        g_autoptr(JSCValue) f2 = jsc_value_new_functionv(ctx, "__falkenCard", G_CALLBACK(js_card), NULL, NULL,
                                                         G_TYPE_BOOLEAN, 6, six);
        jsc_context_set_value(ctx, "__falkenSensitive", f1);
        jsc_context_set_value(ctx, "__falkenCard", f2);
        g_autoptr(JSCValue) done = jsc_context_evaluate_with_source_uri(ctx, FALKEN_READER_JS, -1,
                                                                        "falken-browser:reader.js", 1);
        JSCException *ex = jsc_context_get_exception(ctx);
        if (ex) {
            g_warning("falken-browser: the reader did not load: %s", jsc_exception_get_message(ex));
            jsc_context_clear_exception(ctx);
        }
    }
    return ctx;
}

static void on_window_object_cleared(WebKitScriptWorld *world, WebKitWebPage *page, WebKitFrame *frame,
                                     gpointer user_data)
{
    (void) world;
    (void) user_data;
    if (!webkit_frame_is_main_frame(frame))
        return;
    PageSocket *ps = g_hash_table_lookup(s_pages, page);
    if (ps && ps->frame != frame) {
        if (ps->frame)
            g_object_remove_weak_pointer(G_OBJECT(ps->frame), (gpointer *) &ps->frame);
        ps->frame = frame;
        g_object_add_weak_pointer(G_OBJECT(frame), (gpointer *) &ps->frame);
    }
    JSCContext *ctx = reader_context(frame);
    if (ctx)
        g_object_unref(ctx);
}

static char *error_line(const char *code, const char *hint)
{
    return g_strdup_printf("{\"ok\":false,\"code\":\"%s\",\"hint\":\"%s\"}", code, hint);
}

/* One request line -> one answer line (without its newline). */
static char *answer(PageSocket *ps, const char *line)
{
    if (!ps->page)
        return error_line("PAGE_GONE", "The page is gone.");
    /* (webkit_web_page_get_main_frame is deprecated since 2.48: the frame the page's last document set up) */
    WebKitFrame *frame = ps->frame;
    if (!frame)
        return error_line("PAGE_NOT_READY", "The page is not ready yet.");
    g_autoptr(JSCContext) ctx = reader_context(frame);
    if (!ctx)
        return error_line("PAGE_NOT_READY", "The page is not ready yet.");
    g_autoptr(JSCValue) reader = jsc_context_get_value(ctx, "__falken");
    if (!reader || !jsc_value_is_object(reader))
        return error_line("PAGE_NOT_READY", "The page is not ready yet.");
    g_autoptr(JSCValue) handle = jsc_value_object_get_property(reader, "handleLine");
    if (!handle || !jsc_value_is_function(handle))
        return error_line("PAGE_NOT_READY", "The page is not ready yet.");
    g_autoptr(JSCValue) out = jsc_value_function_call(handle, G_TYPE_STRING, line, G_TYPE_NONE);
    JSCException *ex = jsc_context_get_exception(ctx);
    if (ex) {
        jsc_context_clear_exception(ctx);
        return error_line("PAGE_ERROR", "The page could not be read.");
    }
    if (!out || !jsc_value_is_string(out))
        return error_line("PAGE_ERROR", "The page could not be read.");
    char *s = jsc_value_to_string(out);
    /* JSON.stringify writes no raw line end; a line end here would end the answer early, so none passes */
    for (char *p = s; *p; p++)
        if (*p == '\n' || *p == '\r')
            *p = ' ';
    return s;
}

/* --- The socket -------------------------------------------------------------------------------- */

static void client_free(Client *c)
{
    g_io_stream_close(G_IO_STREAM(c->connection), NULL, NULL);
    g_clear_object(&c->in);
    g_clear_object(&c->connection);
    g_free(c);
}

static void on_line(GObject *source, GAsyncResult *res, gpointer user_data)
{
    Client *c = user_data;
    gsize len = 0;
    g_autoptr(GError) error = NULL;
    g_autofree char *line = g_data_input_stream_read_line_finish_utf8(G_DATA_INPUT_STREAM(source), res, &len, &error);
    if (!line || len > FALKEN_LINE_MAX) {
        client_free(c);
        return;
    }
    g_autofree char *out = answer(c->owner, line);
    GOutputStream *os = g_io_stream_get_output_stream(G_IO_STREAM(c->connection));
    if (!g_output_stream_write_all(os, out, strlen(out), NULL, NULL, NULL)
        || !g_output_stream_write_all(os, "\n", 1, NULL, NULL, NULL)) {
        client_free(c);
        return;
    }
    g_data_input_stream_read_line_async(c->in, G_PRIORITY_DEFAULT, NULL, on_line, c);
}

static gboolean on_incoming(GSocketService *service, GSocketConnection *connection, GObject *source,
                            gpointer user_data)
{
    (void) service;
    (void) source;
    /* Only the user's own programs (the folder already keeps the others out; this is the second lock) */
    g_autoptr(GCredentials) cred = g_socket_get_credentials(g_socket_connection_get_socket(connection), NULL);
    if (!cred || g_credentials_get_unix_user(cred, NULL) != getuid())
        return FALSE;
    Client *c = g_new0(Client, 1);
    c->owner = user_data;
    c->connection = g_object_ref(connection);
    c->in = g_data_input_stream_new(g_io_stream_get_input_stream(G_IO_STREAM(connection)));
    g_data_input_stream_set_newline_type(c->in, G_DATA_STREAM_NEWLINE_TYPE_LF);
    g_data_input_stream_read_line_async(c->in, G_PRIORITY_DEFAULT, NULL, on_line, c);
    return TRUE;
}

/* A folder that is this user's, real (not a link), and that nobody else can enter: made if it is not there. */
static gboolean private_dir(const char *path)
{
    struct stat st;
    if (mkdir(path, 0700) != 0 && errno != EEXIST)
        return FALSE;
    if (lstat(path, &st) != 0 || !S_ISDIR(st.st_mode) || st.st_uid != getuid() || (st.st_mode & 077))
        return FALSE;
    return TRUE;
}

static char *socket_dir(void)
{
    const char *run = g_getenv("XDG_RUNTIME_DIR");
    if (!run || !*run)
        return NULL;
    g_autofree char *falken = g_build_filename(run, "falken", NULL);
    char *dir = g_build_filename(falken, "browser", NULL);
    if (!private_dir(falken) || !private_dir(dir)) {
        g_warning("falken-browser: %s is not a private folder of this user: no socket", dir);
        g_free(dir);
        return NULL;
    }
    return dir;
}

static void page_socket_free(PageSocket *ps)
{
    if (ps->frame)
        g_object_remove_weak_pointer(G_OBJECT(ps->frame), (gpointer *) &ps->frame);
    if (ps->service) {
        g_socket_service_stop(ps->service);
        g_socket_listener_close(G_SOCKET_LISTENER(ps->service));
        g_clear_object(&ps->service);
    }
    if (ps->path) {
        unlink(ps->path);
        s_paths = g_list_remove(s_paths, ps->path);
        g_free(ps->path);
    }
    g_free(ps);
}

static void on_page_gone(gpointer data, GObject *was)
{
    PageSocket *ps = data;
    g_hash_table_remove(s_pages, was);
    ps->page = NULL;
    page_socket_free(ps);
}

static void on_page_created(WebKitWebProcessExtension *extension, WebKitWebPage *page, gpointer user_data)
{
    (void) extension;
    (void) user_data;
    const char *tab = g_getenv("FALKEN_BROWSER_TAB");
    if (!falken_tab_name_ok(tab))
        return; /* a cog that the Falken application did not start: no socket */
    g_autofree char *dir = socket_dir();
    if (!dir)
        return;
    PageSocket *ps = g_new0(PageSocket, 1);
    ps->page = page;
    g_autofree char *name = g_strdup_printf("%s.%ld.%" G_GUINT64_FORMAT ".sock", tab, (long) getpid(),
                                            webkit_web_page_get_id(page));
    ps->path = g_build_filename(dir, name, NULL);
    unlink(ps->path);
    ps->service = g_socket_service_new();
    g_autoptr(GSocketAddress) addr = g_unix_socket_address_new(ps->path);
    g_autoptr(GError) error = NULL;
    mode_t old = umask(077);
    gboolean bound = g_socket_listener_add_address(G_SOCKET_LISTENER(ps->service), addr, G_SOCKET_TYPE_STREAM,
                                                   G_SOCKET_PROTOCOL_DEFAULT, NULL, NULL, &error);
    umask(old);
    if (!bound) {
        g_warning("falken-browser: no socket at %s: %s", ps->path, error->message);
        g_clear_object(&ps->service);
        g_clear_pointer(&ps->path, g_free);
        g_free(ps);
        return;
    }
    s_paths = g_list_prepend(s_paths, ps->path);
    g_signal_connect(ps->service, "incoming", G_CALLBACK(on_incoming), ps);
    g_socket_service_start(ps->service);
    g_hash_table_insert(s_pages, page, ps);
    g_object_weak_ref(G_OBJECT(page), on_page_gone, ps);
}

G_MODULE_EXPORT void webkit_web_process_extension_initialize(WebKitWebProcessExtension *extension)
{
    s_pages = g_hash_table_new(g_direct_hash, g_direct_equal);
    s_world = webkit_script_world_new_with_name("falken-browser");
    g_signal_connect(s_world, "window-object-cleared", G_CALLBACK(on_window_object_cleared), NULL);
    g_signal_connect(extension, "page-created", G_CALLBACK(on_page_created), NULL);
    atexit(remove_sockets);
}
