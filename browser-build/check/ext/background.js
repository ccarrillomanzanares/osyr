// Says hello to the native host, and answers what it says back: a full round trip.
(async () => {
  const info = await browser.runtime.getBrowserInfo();
  const port = browser.runtime.connectNative("osyr_build_check");
  port.onMessage.addListener(message => port.postMessage({ step: "ack", got: message }));
  port.postMessage({ step: "hello", ua: navigator.userAgent, info, language: browser.i18n.getUILanguage() });
})();
