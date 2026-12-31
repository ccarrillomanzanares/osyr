/* osyr-qjs: the JavaScript shell of the tests (host only, never in the image).
 *
 *   osyr-qjs FILE...
 *
 * Each file runs in turn as a script in one global context. The globals added:
 * print(...), readFile(path) (the file as a string) and drainMicrotasks() (the
 * pending promise jobs, now). An uncaught exception ends it with status 1. */
#include <stdio.h>
#include <stdlib.h>

#include "quickjs.h"

static char *slurp(const char *path, size_t *len)
{
    FILE *f = fopen(path, "rb");
    char *buf = NULL, *more;
    size_t size = 0, used = 0, n;

    if (!f)
        return NULL;
    do {
        if (size - used < 4096) {
            size = size ? size * 2 : 65536;
            more = realloc(buf, size + 1);
            if (!more)
                goto fail;
            buf = more;
        }
        n = fread(buf + used, 1, size - used, f);
        used += n;
    } while (n > 0);
    if (ferror(f))
        goto fail;
    fclose(f);
    buf[used] = '\0';   /* JS_Eval wants it */
    *len = used;
    return buf;
fail:
    fclose(f);
    free(buf);
    return NULL;
}

static void show_exception(JSContext *ctx)
{
    JSValue e = JS_GetException(ctx);
    const char *text = JS_ToCString(ctx, e);

    fprintf(stderr, "%s\n", text ? text : "uncaught exception");
    JS_FreeCString(ctx, text);
    if (JS_IsError(ctx, e)) {
        JSValue stack = JS_GetPropertyStr(ctx, e, "stack");
        const char *s = JS_ToCString(ctx, stack);

        if (s)
            fputs(s, stderr);
        JS_FreeCString(ctx, s);
        JS_FreeValue(ctx, stack);
    }
    JS_FreeValue(ctx, e);
}

static int drain(JSRuntime *rt)
{
    JSContext *job;
    int r;

    while ((r = JS_ExecutePendingJob(rt, &job)) > 0)
        ;
    if (r < 0)
        show_exception(job);
    return r;
}

static JSValue js_print(JSContext *ctx, JSValueConst this_val, int argc, JSValueConst *argv)
{
    for (int i = 0; i < argc; i++) {
        size_t len;
        const char *s = JS_ToCStringLen(ctx, &len, argv[i]);

        if (!s)
            return JS_EXCEPTION;
        if (i)
            putchar(' ');
        fwrite(s, 1, len, stdout);
        JS_FreeCString(ctx, s);
    }
    putchar('\n');
    return JS_UNDEFINED;
}

static JSValue js_read_file(JSContext *ctx, JSValueConst this_val, int argc, JSValueConst *argv)
{
    const char *path = JS_ToCString(ctx, argv[0]);
    char *buf;
    size_t len;
    JSValue ret;

    if (!path)
        return JS_EXCEPTION;
    buf = slurp(path, &len);
    ret = buf ? JS_NewStringLen(ctx, buf, len) : JS_ThrowTypeError(ctx, "readFile: cannot read %s", path);
    free(buf);
    JS_FreeCString(ctx, path);
    return ret;
}

static JSValue js_drain(JSContext *ctx, JSValueConst this_val, int argc, JSValueConst *argv)
{
    if (drain(JS_GetRuntime(ctx)) < 0)
        return JS_ThrowTypeError(ctx, "drainMicrotasks: a job failed");
    return JS_UNDEFINED;
}

int main(int argc, char **argv)
{
    JSRuntime *rt = JS_NewRuntime();
    JSContext *ctx = rt ? JS_NewContext(rt) : NULL;
    JSValue global;
    int status = 0;

    if (!ctx) {
        fputs("osyr-qjs: no memory\n", stderr);
        return 1;
    }
    global = JS_GetGlobalObject(ctx);
    JS_SetPropertyStr(ctx, global, "print", JS_NewCFunction(ctx, js_print, "print", 1));
    JS_SetPropertyStr(ctx, global, "readFile", JS_NewCFunction(ctx, js_read_file, "readFile", 1));
    JS_SetPropertyStr(ctx, global, "drainMicrotasks", JS_NewCFunction(ctx, js_drain, "drainMicrotasks", 0));
    JS_FreeValue(ctx, global);

    for (int i = 1; i < argc && !status; i++) {
        size_t len;
        char *src = slurp(argv[i], &len);
        JSValue v;

        if (!src) {
            fprintf(stderr, "osyr-qjs: cannot read %s\n", argv[i]);
            status = 1;
            break;
        }
        v = JS_Eval(ctx, src, len, argv[i], JS_EVAL_TYPE_GLOBAL);
        free(src);
        if (JS_IsException(v)) {
            show_exception(ctx);
            status = 1;
        } else if (drain(rt) < 0) {
            status = 1;
        }
        JS_FreeValue(ctx, v);
    }
    fflush(stdout);
    /* (no teardown: the process ends, and JS_FreeRuntime asserts on what a test left alive) */
    return status;
}
