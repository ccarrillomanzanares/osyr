/*
 * The Falken browser's WebKit web extension (WPE WebKit 2.0 web process extension API).
 *
 * cog loads it in each page's process (--web-extensions-dir). It listens on nothing: for each page it connects to
 * the browser's link, $XDG_RUNTIME_DIR/falken/browser-link/link.sock (the only thing in a folder only this user can
 * enter, 0700, checked before use; cog shows the web process's sandbox that folder read-only and nothing else of
 * the runtime folder), says which page of its process it is ({"page": N}), and then answers the requests the link
 * sends, one JSON object per line, one JSON line back for each. The link knows the process from the kernel
 * (SO_PEERCRED) and binds it to the tab whose cog started it: a page's process can only speak for itself. When the
 * link is not there (not started yet, or started again) it tries again, every half second to every two.
 *
 * The requests are answered by reader.js, run in an isolated script world: the page's own scripts cannot see it,
 * call it or change what it uses. The fields it refuses, and that it never reads the value of, are decided by
 * policy.c (tested on the build machine).
 *
 * Only a cog the Falken application started links (FALKEN_BROWSER_TAB is set, a plain name).
 *
 * A paste (cog's patch 0009): when the person presses Ctrl+V in the tab on show, cog reads the desktop's clipboard
 * and sends it here as a WebKit user message, "osyr-paste-text" (UTF-8) or "osyr-paste-image" (a PNG picture); only
 * cog can send those (a page cannot). The focused element of the frame that has the focus, of any site (this world
 * is in every frame of the page, see focused_frame), gets a "paste" event carrying it (a DataTransfer: the text, or
 * the picture as a file); when the page does not take it, text is typed in as an edit (insertText). The answer says
 * "done", or "nowhere" when no frame has the focus: nothing is pasted any other way.
 * "osyr-key-command" (after the person's Ctrl+C or Ctrl+A): whether the engine should copy or select all itself
 * (KEY_COMMAND_JS below), asked in that same frame.
 *
 * Work not sent (cog's sleeping tabs, BROWSER-PLAN 14.12): a trusted "input" or "change" event in any frame (a box
 * ticked, a choice in a list, a slider, a file chosen, text typed), and a field the assistant wrote or the vault
 * filled (reader.js), send "osyr-form-touched" to cog, once per document: cog marks the tab "typed", kept awake until
 * its next page.
 */
#include <errno.h>
#include <stdbool.h>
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

#define RETRY_FIRST_MS 500
#define RETRY_MAX_MS 2000

typedef struct {
    WebKitWebPage *page;  /* weak */
    WebKitFrame *frame;   /* weak: the page's main frame, as its last document set it up */
    GPtrArray *frames;    /* GWeakRef *: every frame of the page this world was set up in (the main one too) */
    guint64 id;
    GSocketConnection *connection;
    GDataInputStream *in;
    GCancellable *cancel;
    guint retry;          /* the timeout that links again, or 0 */
    guint wait_ms;
} PageSocket;

static WebKitScriptWorld *s_world;
static GHashTable *s_pages; /* WebKitWebPage -> PageSocket */

/* --- The script world ------------------------------------------------------------------------- */

static gboolean js_sensitive(const char *type, const char *ac, const char *name, const char *id,
                             const char *placeholder, const char *label, const char *inputmode,
                             const char *maxlength, gpointer user_data)
{
    (void) user_data;
    return falken_sensitive(type, ac, name, id, placeholder, label, inputmode, maxlength) ? TRUE : FALSE;
}

static gboolean js_card(const char *type, const char *ac, const char *name, const char *id,
                        const char *placeholder, const char *label, const char *inputmode,
                        const char *maxlength, gpointer user_data)
{
    (void) user_data;
    return falken_card(type, ac, name, id, placeholder, label, inputmode, maxlength) ? TRUE : FALSE;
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
        GType eight[8] = {G_TYPE_STRING, G_TYPE_STRING, G_TYPE_STRING, G_TYPE_STRING, G_TYPE_STRING, G_TYPE_STRING,
                          G_TYPE_STRING, G_TYPE_STRING};
        g_autoptr(JSCValue) f1 = jsc_value_new_functionv(ctx, "__falkenSensitive", G_CALLBACK(js_sensitive), NULL,
                                                         NULL, G_TYPE_BOOLEAN, 8, eight);
        g_autoptr(JSCValue) f2 = jsc_value_new_functionv(ctx, "__falkenCard", G_CALLBACK(js_card), NULL, NULL,
                                                         G_TYPE_BOOLEAN, 8, eight);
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

/* cog's 0009: WPE WebKit runs the editing keys (Ctrl+C, Ctrl+A) only where the focus can be edited; for a page's
 * text, cog asks here after the key, and runs the engine's own Copy or Select All when the answer is "do": the focus
 * cannot be edited (else WebKit did it already) and the page did not take the key itself (preventDefault on its
 * keydown, as a web terminal does for Ctrl+C). The last trusted keydown of the document is kept for that. */
static const char KEY_WATCH_JS[] =
    "window.addEventListener('keydown', function (e) { if (e.isTrusted) window.__osyrKey = e; }, true);";

static const char KEY_COMMAND_JS[] =
    "(function (cmd) {\n"
    "  let doc = document, t = doc.activeElement, inner = false;\n"
    "  for (let i = 0; t && t.tagName === 'IFRAME' && i < 8; i++) {\n"
    "    let d = null;\n"
    "    try { d = t.contentDocument; } catch (e) { d = null; }\n"
    "    if (!d) return 'do';\n"
    "    doc = d; t = doc.activeElement; inner = true;\n"
    "  }\n"
    "  const field = t && (t.isContentEditable || t.tagName === 'TEXTAREA' || (t.tagName === 'INPUT' &&\n"
    "    !/^(button|checkbox|color|file|hidden|image|radio|range|reset|submit)$/i.test(t.type)));\n"
    "  if (field) return 'skip';\n"
    "  if (inner) return 'do';\n"
    "  const e = window.__osyrKey;\n"
    "  const keys = cmd === 'copy' ? ['c', 'C', 'Insert'] : ['a', 'A'];\n"
    "  if (!e || !e.ctrlKey || e.defaultPrevented || keys.indexOf(e.key) < 0) return 'skip';\n"
    "  return 'do';\n"
    "})";

/* Work not sent in this document: the person's own input or change (a trusted event: a page's script cannot make
 * one), told once */
static const char FORM_WATCH_JS[] =
    "(function () {\n"
    "  const told = globalThis.__osyrTouched;\n"
    "  let said = false;\n"
    "  const touched = function (e) {\n"
    "    if (said || !e.isTrusted || typeof told !== 'function') return;\n"
    "    said = true;\n"
    "    told();\n"
    "  };\n"
    "  window.addEventListener('input', touched, true);\n"
    "  window.addEventListener('change', touched, true);\n"
    "})();";

/* __osyrTouched() in this world: "osyr-form-touched" to cog (the page by its id: it may be gone) */
static void js_touched(gpointer user_data)
{
    guint64 id = *(guint64 *) user_data;
    GHashTableIter it;
    gpointer key, value;
    g_hash_table_iter_init(&it, s_pages);
    while (g_hash_table_iter_next(&it, &key, &value)) {
        PageSocket *ps = value;
        if (ps->page && ps->id == id) {
            webkit_web_page_send_message_to_view(ps->page, webkit_user_message_new("osyr-form-touched", NULL), NULL,
                                                 NULL, NULL);
            return;
        }
    }
}

static void remember_frame(PageSocket *ps, WebKitFrame *frame)
{
    for (guint i = ps->frames->len; i-- > 0;) {
        g_autoptr(WebKitFrame) f = g_weak_ref_get(g_ptr_array_index(ps->frames, i));
        if (f == frame)
            return;
        if (!f)
            g_ptr_array_remove_index_fast(ps->frames, i); /* (a frame gone) */
    }
    GWeakRef *ref = g_new0(GWeakRef, 1);
    g_weak_ref_init(ref, frame);
    g_ptr_array_add(ps->frames, ref);
}

static void free_frame_ref(gpointer data)
{
    g_weak_ref_clear(data);
    g_free(data);
}

static void on_window_object_cleared(WebKitScriptWorld *world, WebKitWebPage *page, WebKitFrame *frame,
                                     gpointer user_data)
{
    (void) world;
    (void) user_data;
    PageSocket *ps = g_hash_table_lookup(s_pages, page);
    if (!ps)
        return; /* (not a page of a tab: no link, no paste, nothing kept) */
    remember_frame(ps, frame);
    bool is_main = webkit_frame_is_main_frame(frame);
    if (is_main && ps->frame != frame) {
        if (ps->frame)
            g_object_remove_weak_pointer(G_OBJECT(ps->frame), (gpointer *) &ps->frame);
        ps->frame = frame;
        g_object_add_weak_pointer(G_OBJECT(frame), (gpointer *) &ps->frame);
    }
    g_autoptr(JSCContext) ctx = webkit_frame_get_js_context_for_script_world(frame, s_world);
    if (!ctx)
        return;
    guint64 *id = g_new(guint64, 1);
    *id = ps->id;
    g_autoptr(JSCValue) fn = jsc_value_new_function(ctx, "__osyrTouched", G_CALLBACK(js_touched), id, g_free,
                                                    G_TYPE_NONE, 0);
    jsc_context_set_value(ctx, "__osyrTouched", fn);
    /* (the person's last key in this document, for a copy or select-all key; and work not sent: see above) */
    g_autoptr(JSCValue) r1 = jsc_context_evaluate(ctx, KEY_WATCH_JS, -1);
    g_autoptr(JSCValue) r2 = jsc_context_evaluate(ctx, FORM_WATCH_JS, -1);
    if (jsc_context_get_exception(ctx))
        jsc_context_clear_exception(ctx);
    if (is_main) {
        g_autoptr(JSCContext) reader = reader_context(frame); /* (the reader: the main frame's alone) */
    }
}

/* The frame that has the person's focus: its document has the focus and its focused element is no frame (a frame
 * of any site: this world is in each). NULL when none says so. A new reference. */
static WebKitFrame *focused_frame(PageSocket *ps)
{
    static const char FOCUS_JS[] =
        "document.hasFocus() && !(document.activeElement && /^(IFRAME|FRAME)$/.test(document.activeElement.tagName))";
    for (guint i = 0; ps && i < ps->frames->len; i++) {
        g_autoptr(WebKitFrame) f = g_weak_ref_get(g_ptr_array_index(ps->frames, i));
        g_autoptr(JSCContext) ctx = f ? webkit_frame_get_js_context_for_script_world(f, s_world) : NULL;
        if (!ctx)
            continue;
        g_autoptr(JSCValue) yes = jsc_context_evaluate(ctx, FOCUS_JS, -1);
        if (jsc_context_get_exception(ctx))
            jsc_context_clear_exception(ctx);
        else if (yes && jsc_value_to_boolean(yes))
            return g_steal_pointer(&f);
    }
    return NULL;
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

/* --- The link ---------------------------------------------------------------------------------- */

static void link_later(PageSocket *ps);

static void link_close(PageSocket *ps)
{
    if (ps->cancel) {
        g_cancellable_cancel(ps->cancel);
        g_clear_object(&ps->cancel);
    }
    if (ps->connection)
        g_io_stream_close(G_IO_STREAM(ps->connection), NULL, NULL);
    g_clear_object(&ps->in);
    g_clear_object(&ps->connection);
}

static void on_line(GObject *source, GAsyncResult *res, gpointer user_data)
{
    gsize len = 0;
    g_autoptr(GError) error = NULL;
    g_autofree char *line = g_data_input_stream_read_line_finish_utf8(G_DATA_INPUT_STREAM(source), res, &len, &error);
    if (g_error_matches(error, G_IO_ERROR, G_IO_ERROR_CANCELLED))
        return; /* the page is gone, or its link was closed: user_data may be gone too */
    PageSocket *ps = user_data;
    if (!line || len > FALKEN_LINE_MAX) {
        link_close(ps);
        link_later(ps);
        return;
    }
    g_autofree char *out = answer(ps, line);
    GOutputStream *os = g_io_stream_get_output_stream(G_IO_STREAM(ps->connection));
    if (!g_output_stream_write_all(os, out, strlen(out), NULL, NULL, NULL)
        || !g_output_stream_write_all(os, "\n", 1, NULL, NULL, NULL)) {
        link_close(ps);
        link_later(ps);
        return;
    }
    g_data_input_stream_read_line_async(ps->in, G_PRIORITY_DEFAULT, ps->cancel, on_line, ps);
}

/* A folder that is this user's, real (not a link), and that nobody else can enter. Never made here: the link
 * makes it (and in the sandbox it is read-only). */
static gboolean private_dir(const char *path)
{
    struct stat st;
    return lstat(path, &st) == 0 && S_ISDIR(st.st_mode) && st.st_uid == getuid() && !(st.st_mode & 077);
}

static char *link_path(void)
{
    const char *run = g_getenv("XDG_RUNTIME_DIR");
    if (!run || !*run)
        return NULL;
    g_autofree char *falken = g_build_filename(run, "falken", NULL);
    g_autofree char *dir = g_build_filename(falken, "browser-link", NULL);
    if (!private_dir(falken) || !private_dir(dir))
        return NULL;
    char *path = g_build_filename(dir, "link.sock", NULL);
    struct stat st;
    if (lstat(path, &st) != 0 || !S_ISSOCK(st.st_mode) || st.st_uid != getuid()) {
        g_free(path);
        return NULL;
    }
    return path;
}

/* Connects this page to the link and says which page it is; FALSE when the link is not there. */
static gboolean link_now(PageSocket *ps)
{
    g_autofree char *path = link_path();
    if (!path || !ps->page)
        return FALSE;
    g_autoptr(GSocketClient) client = g_socket_client_new();
    g_autoptr(GSocketAddress) addr = g_unix_socket_address_new(path);
    g_autoptr(GSocketConnection) connection = g_socket_client_connect(client, G_SOCKET_CONNECTABLE(addr), NULL, NULL);
    if (!connection)
        return FALSE;
    /* The link is this user's (the folder is already this user's alone: this is the second lock) */
    /* (not through GCredentials: in the sandbox's PID namespace the link's pid is 0, and GLib then refuses
     * the whole credentials; see falken_link_peer_ok) */
    if (!falken_link_peer_ok(g_socket_get_fd(g_socket_connection_get_socket(connection))))
        return FALSE;
    g_autofree char *hello = g_strdup_printf("{\"page\":%" G_GUINT64_FORMAT "}\n", ps->id);
    GOutputStream *os = g_io_stream_get_output_stream(G_IO_STREAM(connection));
    if (!g_output_stream_write_all(os, hello, strlen(hello), NULL, NULL, NULL))
        return FALSE;
    ps->connection = g_steal_pointer(&connection);
    ps->in = g_data_input_stream_new(g_io_stream_get_input_stream(G_IO_STREAM(ps->connection)));
    g_data_input_stream_set_newline_type(ps->in, G_DATA_STREAM_NEWLINE_TYPE_LF);
    ps->cancel = g_cancellable_new();
    ps->wait_ms = RETRY_FIRST_MS;
    g_data_input_stream_read_line_async(ps->in, G_PRIORITY_DEFAULT, ps->cancel, on_line, ps);
    return TRUE;
}

static gboolean on_retry(gpointer user_data)
{
    PageSocket *ps = user_data;
    ps->retry = 0;
    if (!link_now(ps))
        link_later(ps);
    return G_SOURCE_REMOVE;
}

static void link_later(PageSocket *ps)
{
    if (ps->retry || !ps->page)
        return;
    ps->retry = g_timeout_add(ps->wait_ms, on_retry, ps);
    ps->wait_ms = MIN(ps->wait_ms * 2, RETRY_MAX_MS);
}

static void page_socket_free(PageSocket *ps)
{
    g_ptr_array_unref(ps->frames);
    if (ps->frame)
        g_object_remove_weak_pointer(G_OBJECT(ps->frame), (gpointer *) &ps->frame);
    if (ps->retry)
        g_source_remove(ps->retry);
    link_close(ps);
    g_free(ps);
}

static void on_page_gone(gpointer data, GObject *was)
{
    PageSocket *ps = data;
    g_hash_table_remove(s_pages, was);
    ps->page = NULL;
    page_socket_free(ps);
}

/* --- A paste from the person (cog's 0009) --------------------------------------------------------- */

#define PASTE_TEXT_MAX (4u << 20)
#define PASTE_IMAGE_MAX (16u << 20)

static const char PASTE_JS[] =
    "(function (kind, data) {\n"
    "  let doc = document, t = doc.activeElement;\n"
    "  for (let i = 0; t && t.tagName === 'IFRAME' && i < 8; i++) {\n"
    "    let inner = null;\n"
    "    try { inner = t.contentDocument; } catch (e) { inner = null; }\n"
    "    if (!inner) return 'elsewhere';\n"
    "    doc = inner; t = doc.activeElement;\n"
    "  }\n"
    "  t = t || doc.body || doc.documentElement;\n"
    "  if (!t) return 'nothing';\n"
    "  const win = doc.defaultView || window;\n"
    "  const dt = new win.DataTransfer();\n"
    "  if (kind === 'text') dt.setData('text/plain', data);\n"
    "  else dt.items.add(new win.File([data], 'pasted-image.png', {type: 'image/png'}));\n"
    "  const ev = new win.ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true, composed: true});\n"
    "  const go = t.dispatchEvent(ev);\n"
    "  if (go && kind === 'text') doc.execCommand('insertText', false, data);\n"
    "  return 'done';\n"
    "})";

static gboolean on_user_message(WebKitWebPage *page, WebKitUserMessage *message, gpointer user_data)
{
    PageSocket *ps = user_data;
    (void) page;
    const char *name = webkit_user_message_get_name(message);
    bool text = !g_strcmp0(name, "osyr-paste-text"), image = !g_strcmp0(name, "osyr-paste-image");
    bool key = !g_strcmp0(name, "osyr-key-command");
    if (!text && !image && !key)
        return FALSE;
    GVariant *param = webkit_user_message_get_parameters(message);
    const char *said = "refused";
    /* (the frame that has the focus; else the main frame, whose script finds a frame of the same site in it, and
     * answers 'elsewhere' for one of another site: none had the focus, nothing is pasted) */
    g_autoptr(WebKitFrame) frame = focused_frame(ps);
    if (!frame && ps && ps->frame)
        frame = g_object_ref(ps->frame);
    g_autoptr(JSCContext) ctx = frame ? webkit_frame_get_js_context_for_script_world(frame, s_world) : NULL;
    if (ctx && param && key && g_variant_is_of_type(param, G_VARIANT_TYPE_STRING)) {
        const char *cmd = g_variant_get_string(param, NULL);
        said = "skip";
        if (!strcmp(cmd, "copy") || !strcmp(cmd, "select-all")) {
            g_autoptr(JSCValue) fn = jsc_context_evaluate(ctx, KEY_COMMAND_JS, -1);
            g_autoptr(JSCValue) out = fn ? jsc_value_function_call(fn, G_TYPE_STRING, cmd, G_TYPE_NONE) : NULL;
            g_autofree char *got = out && jsc_value_is_string(out) ? jsc_value_to_string(out) : NULL;
            said = !g_strcmp0(got, "do") ? "do" : "skip";
        }
    } else if (ctx && param && text && g_variant_is_of_type(param, G_VARIANT_TYPE_STRING)) {
        gsize len = 0;
        const char *s = g_variant_get_string(param, &len);
        if (len <= PASTE_TEXT_MAX) {
            g_autoptr(JSCValue) fn = jsc_context_evaluate(ctx, PASTE_JS, -1);
            g_autoptr(JSCValue) out = fn ? jsc_value_function_call(fn, G_TYPE_STRING, "text", G_TYPE_STRING, s,
                                                                   G_TYPE_NONE) : NULL;
            g_autofree char *got = out && jsc_value_is_string(out) ? jsc_value_to_string(out) : NULL;
            said = !g_strcmp0(got, "elsewhere") ? "nowhere" : got ? "done" : "refused";
        }
    } else if (ctx && param && image && g_variant_is_of_type(param, G_VARIANT_TYPE_BYTESTRING)) {
        GBytes *png = g_variant_get_data_as_bytes(param);
        gsize len = g_bytes_get_size(png);
        static const guint8 magic[8] = {0x89, 'P', 'N', 'G', '\r', '\n', 0x1a, '\n'};
        if (len >= 8 && len <= PASTE_IMAGE_MAX && !memcmp(g_bytes_get_data(png, NULL), magic, 8)) {
            g_autoptr(JSCValue) fn = jsc_context_evaluate(ctx, PASTE_JS, -1);
            /* (copied into memory of JavaScriptCore's own: an outside buffer would end the process, JSC's Gigacage) */
            g_autoptr(JSCValue) buf = jsc_value_new_typed_array(ctx, JSC_TYPED_ARRAY_UINT8, len);
            gsize room = 0;
            guint8 *into = buf ? jsc_value_typed_array_get_data(buf, &room) : NULL;
            if (into && room == len)
                memcpy(into, g_bytes_get_data(png, NULL), len);
            else
                g_clear_object(&buf);
            g_autoptr(JSCValue) out = fn && buf ? jsc_value_function_call(fn, G_TYPE_STRING, "image", JSC_TYPE_VALUE,
                                                                          buf, G_TYPE_NONE) : NULL;
            g_autofree char *got = out && jsc_value_is_string(out) ? jsc_value_to_string(out) : NULL;
            said = !g_strcmp0(got, "elsewhere") ? "nowhere" : got ? "done" : "refused";
        }
        g_bytes_unref(png);
    }
    if (ctx && jsc_context_get_exception(ctx))
        jsc_context_clear_exception(ctx);
    webkit_user_message_send_reply(message, webkit_user_message_new(said, NULL));
    return TRUE;
}

static void on_page_created(WebKitWebProcessExtension *extension, WebKitWebPage *page, gpointer user_data)
{
    (void) extension;
    (void) user_data;
    if (!falken_tab_name_ok(g_getenv("FALKEN_BROWSER_TAB")))
        return; /* a cog that the Falken application did not start: no link */
    PageSocket *ps = g_new0(PageSocket, 1);
    ps->page = page;
    ps->id = webkit_web_page_get_id(page);
    ps->wait_ms = RETRY_FIRST_MS;
    ps->frames = g_ptr_array_new_with_free_func(free_frame_ref);
    g_hash_table_insert(s_pages, page, ps);
    g_object_weak_ref(G_OBJECT(page), on_page_gone, ps);
    g_signal_connect(page, "user-message-received", G_CALLBACK(on_user_message), ps);
    if (!link_now(ps))
        link_later(ps);
}

G_MODULE_EXPORT void webkit_web_process_extension_initialize(WebKitWebProcessExtension *extension)
{
    s_pages = g_hash_table_new(g_direct_hash, g_direct_equal);
    s_world = webkit_script_world_new_with_name("falken-browser");
    g_signal_connect(s_world, "window-object-cleared", G_CALLBACK(on_window_object_cleared), NULL);
    g_signal_connect(extension, "page-created", G_CALLBACK(on_page_created), NULL);
}
