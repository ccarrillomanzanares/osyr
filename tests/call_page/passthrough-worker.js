// Test only: stands in for WebKit's GStreamer stub transform (plan 4.3.1). Frames pass untouched and the page's
// own worker never sees them.
self.onrtctransform = (e) => { e.transformer.readable.pipeTo(e.transformer.writable).catch(() => {}); };
