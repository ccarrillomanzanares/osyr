// The Falken browser's reader: runs in an isolated script world of each page (WebKitScriptWorld "falken-browser"),
// so the page's own scripts can neither see it nor change the functions it uses. The extension (extension.c) calls
// __falken.handleLine(line) with one request (a JSON line) and sends back what it returns.
//
// Two functions come from the C side, the same ones the build machine tests (policy.c):
//   __falkenSensitive(type, autocomplete, name, id, placeholder, label, inputmode, maxlength)  password, code, card
//   __falkenCard(type, autocomplete, name, id, placeholder, label, inputmode, maxlength)       a payment field
// The value of a sensitive field is never read here, so it can never be sent: every input is checked, whatever it
// looks like (a password field dressed as a button is still a password field), and an input's value is a label only
// for a submit, button or reset input (whose value is its words).
(function () {
  'use strict';
  if (globalThis.__falken) return;
  const SENSITIVE = globalThis.__falkenSensitive, CARD = globalThis.__falkenCard;
  // (from the C side too: tells cog the page has form work not sent, so its tab is kept awake; see extension.c)
  const TOUCHED = globalThis.__osyrTouched;
  const TICKET_LIFE = 300000;  // ms: as long as the host's confirmation
  const FIELDS_LISTED = 100;   // fields of a form a press preview lists (with how many there are in all)
  const VALUE_SHOWN = 2000;    // characters of a value a preview gives whole; a longer one is given by its length
  const SEL = 'a[href], button, input, textarea, select, [role=button], [role=link], [role=textbox], ' +
              '[contenteditable=""], [contenteditable=true]';
  // What the engine says of this page: document.visibilityState, read through the prototype (a page cannot shadow
  // it). cog hides a page under a window it opened (a sign-in popup) and shows it again when that closes.
  const visibility = (() => { try { return Object.getOwnPropertyDescriptor(Document.prototype, 'visibilityState').get; }
                              catch (e) { return null; } })();
  const shownNow = () => { try { return !visibility || visibility.call(document) !== 'hidden'; } catch (e) { return true; } };
  const state = {items: [], tickets: new Map(), stamp: Date.now(), hidden: !shownNow(), written: new WeakSet(),
                 vaulted: new WeakSet(), logins: new Map(), secrets: []};

  // The page on show in a tab is the one shown last and not hidden since (a page kept for 'back' is hidden)
  // (only the browser's own events: a page's script can dispatch a pagehide of its own)
  addEventListener('pageshow', e => { if (e.isTrusted) { state.stamp = Date.now(); state.hidden = !shownNow(); } }, true);
  addEventListener('pagehide', e => { if (e.isTrusted) state.hidden = true; }, true);
  try { document.addEventListener('DOMContentLoaded', () => { state.stamp = Date.now(); }, true); } catch (e) {}
  // Hidden under a popup, and shown again (then it is the page shown last)
  try {
    document.addEventListener('visibilitychange', e => {
      if (!e.isTrusted) return;
      if (shownNow()) { state.stamp = Date.now(); state.hidden = false; } else state.hidden = true;
    }, true);
  } catch (e) {}

  // Getters taken from the prototypes: a page cannot shadow them with an element named "action" or "elements"
  const getter = (proto, name) => Object.getOwnPropertyDescriptor(proto, name).get;
  const formAction = getter(HTMLFormElement.prototype, 'action');
  const formElements = getter(HTMLFormElement.prototype, 'elements');
  const inputValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
  const areaValue = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value');

  const str = x => (x === null || x === undefined) ? '' : String(x);
  // <part> (a piece of a string, its ends moved in so as never to split a UTF-16 pair: half an emoji cannot be written
  // as UTF-8, on the other browser's way)
  const high = (s, i) => i >= 0 && i < s.length && s.charCodeAt(i) >= 0xD800 && s.charCodeAt(i) <= 0xDBFF;
  const low = (s, i) => i >= 0 && i < s.length && s.charCodeAt(i) >= 0xDC00 && s.charCodeAt(i) <= 0xDFFF;
  const part = (s, a, b) => s.slice(high(s, a - 1) && low(s, a) ? a + 1 : a, high(s, b - 1) && low(s, b) ? b - 1 : b);
  // </part>
  const clean = (s, n) => part(str(s).replace(/\s+/g, ' ').trim(), 0, n || 80);
  const attr = (e, a) => str(e.getAttribute && e.getAttribute(a));
  const tagOf = e => str(e.tagName).toLowerCase();

  function visible(e) {
    const r = e.getBoundingClientRect();
    if (!(r.width > 0 && r.height > 0)) return false;
    const st = getComputedStyle(e);
    return st.visibility !== 'hidden' && st.display !== 'none';
  }

  function kindOf(e) {
    const tag = tagOf(e), role = attr(e, 'role').toLowerCase();
    if ((tag === 'a' && e.hasAttribute('href')) || role === 'link') return 'link';
    if (tag === 'button' || role === 'button' ||
        (tag === 'input' && ['submit', 'button', 'reset', 'image'].includes(str(e.type).toLowerCase()))) return 'button';
    return 'field';
  }

  function fieldType(e) {
    const tag = tagOf(e);
    if (tag === 'input') return str(e.type).toLowerCase() || 'text';
    if (tag === 'textarea' || tag === 'select') return tag;
    return 'text';  // contenteditable, role=textbox
  }

  function fieldLabel(e, n) {
    let l = attr(e, 'aria-label');
    if (!l && e.labels && e.labels.length) l = e.labels[0].innerText;
    if (!l) {
      const by = attr(e, 'aria-labelledby');
      const el = by && document.getElementById(by.split(/\s+/)[0]);
      if (el) l = el.innerText;
    }
    return clean(l || attr(e, 'placeholder') || attr(e, 'name') || attr(e, 'title') || attr(e, 'id'), n || 60);
  }

  const BUTTON_INPUTS = ['submit', 'button', 'reset'];

  function label(e, kind) {
    if (kind === 'field') return fieldLabel(e);
    let l = e.innerText;
    if (!clean(l) && tagOf(e) === 'input') {
      // (a submit, button or reset input's own value is its words; any other input's value is never a label)
      l = (BUTTON_INPUTS.includes(str(e.type).toLowerCase()) ? inputValue.get.call(e) : '') || attr(e, 'alt');
    }
    if (!clean(l)) {
      const img = e.querySelector && e.querySelector('img[alt]');
      l = attr(e, 'aria-label') || attr(e, 'title') || (img ? attr(img, 'alt') : '');
    }
    return clean(l, 60);
  }

  // The element's own words besides its visible text: what the risk of following or pressing it is judged by (never
  // the page's title)
  // (each whole: it is judged whole and shown cut. `whole` is a button's or a link's text, never a field's value)
  const own = (e, kind) => {
    const by = str(attr(e, 'aria-labelledby')).split(/\s+/).filter(Boolean)
      .map(i => { const o = document.getElementById(i); return o ? o.textContent : ''; }).join(' ');
    const alts = e.querySelectorAll ? Array.from(e.querySelectorAll('img[alt]'), i => attr(i, 'alt')) : [];
    if (tagOf(e) === 'input') alts.push(attr(e, 'alt'));
    let whole = kind === 'field' ? '' : e.innerText;
    if (kind !== 'field' && !clean(whole) && tagOf(e) === 'input'
        && BUTTON_INPUTS.includes(str(e.type).toLowerCase())) whole = inputValue.get.call(e);
    return {aria: clean(attr(e, 'aria-label'), 2000), title: clean(attr(e, 'title'), 2000),
            labelledby: clean(by, 2000), alt: clean(alts.join(' '), 2000), whole: clean(whole, 2000)};
  };

  // What policy.c decides on: the whole label (not the cut one the agent is shown), and inputmode and maxlength
  function words(e) {
    return [fieldType(e), attr(e, 'autocomplete'), attr(e, 'name'), attr(e, 'id'), attr(e, 'placeholder'),
            fieldLabel(e, 8000), attr(e, 'inputmode'), attr(e, 'maxlength')];
  }
  const typable = e => ['input', 'textarea', 'select'].includes(tagOf(e)) || kindOf(e) === 'field';
  // A field is secret when policy.c says so, when the vault filled it, or when it was a password field before the
  // page changed its type (a "show password" eye turns it into a text field: its value is still never read)
  const sensitive = e => state.vaulted.has(e) || !!SENSITIVE.apply(null, words(e));
  try {
    new MutationObserver(list => {
      for (const m of list) {
        if (m.attributeName === 'type' && str(m.oldValue).toLowerCase() === 'password') state.vaulted.add(m.target);
      }
    }).observe(document, {subtree: true, attributes: true, attributeFilter: ['type'], attributeOldValue: true});
  } catch (e) {}
  const card = e => !!CARD.apply(null, words(e));

  // The value of a field that is not sensitive (the caller checks first)
  function valueOf(e) {
    const tag = tagOf(e), type = fieldType(e);
    if (tag === 'select') {
      return Array.from(e.selectedOptions || []).map(o => clean(o.text, 60)).join(', ');
    }
    if (type === 'checkbox' || type === 'radio') return e.checked ? 'checked' : '';
    if (type === 'file') return Array.from(e.files || []).map(f => f.name).join(', ');
    if (tag === 'input') return inputValue.get.call(e);
    if (tag === 'textarea') return areaValue.get.call(e);
    return str(e.innerText);
  }

  function hello() {
    return {ok: true, url: location.href, origin: location.origin, title: clean(document.title, 200), state: document.readyState,
            hidden: state.hidden, shown: shownNow(), stamp: state.stamp};
  }

  function read(req) {
    const max = Math.max(100, Math.min(Number(req.max) || 2200, 200000));
    const itemsMax = Math.max(0, Math.min(Number(req.items) || 30, 300));
    state.items = [];
    const items = [];
    for (const e of document.querySelectorAll(SEL)) {
      if (items.length >= itemsMax) break;
      if (str(e.type).toLowerCase() === 'hidden' || e.disabled || !visible(e)) continue;
      const kind = kindOf(e), n = items.length + 1;
      const secret = typable(e) && sensitive(e);
      const it = {n, kind, label: label(e, kind)};
      if (secret) it.sensitive = true;
      const rec = {el: e, kind, href: ''};
      if (kind === 'link') it.href = rec.href = part(str(e.href), 0, 2000);  // what follow opens: as read now
      if (kind === 'field') {
        it.type = fieldType(e);
        if (!secret) {
          const v = clean(valueOf(e), 80);
          if (v) it.value = v;
        }
      }
      state.items.push(rec);
      items.push(it);
    }
    const text = str(document.body ? document.body.innerText : '').replace(/\n{3,}/g, '\n\n').trim();
    // (the HTTP status of the page's own load, where WebKit gives it: a "not found" page says 404 here whatever
    // its title; 0 or missing when it does not, and then the agent reads the title only)
    let status = 0;
    try {
      const nav = performance.getEntriesByType('navigation')[0];
      status = nav && Number.isInteger(nav.responseStatus) ? nav.responseStatus : 0;
    } catch (e) { status = 0; }
    return {ok: true, title: clean(document.title, 200), url: location.href, text: part(text, 0, max),
            truncated: text.length > max, items, status};
  }

  const fold = s => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();

  function find(req) {
    const w = fold(clean(req.words, 200));
    if (!w) return {ok: false, code: 'BAD_REQUEST', hint: 'Say which words to look for.'};
    const text = part(str(document.body ? document.body.innerText : ''), 0, 1000000);
    let folded = '';
    const at = [];  // where each folded character came from
    for (let i = 0; i < text.length; i++) {
      const f = fold(text[i]);
      for (let k = 0; k < f.length; k++) at.push(i);
      folded += f;
    }
    const max = Math.max(1, Math.min(Number(req.max) || 5, 20));
    const matches = [];
    let total = 0;
    for (let i = folded.indexOf(w); i >= 0; i = folded.indexOf(w, i + w.length)) {
      total++;
      if (matches.length < max) {
        const a = at[i], b = at[Math.min(i + w.length, at.length - 1)];
        matches.push({text: clean(part(text, Math.max(0, a - 120), b + 120), 300)});
      }
    }
    try { if (total && typeof window.find === 'function') window.find(clean(req.words, 200)); } catch (e) {}
    return {ok: true, url: location.href, total, matches};
  }

  function record(n) {
    const rec = state.items[Number(n) - 1];
    if (!Number.isInteger(Number(n)) || !rec) {
      return [null, {ok: false, code: 'NO_SUCH_ITEM', hint: 'There is no such number: browser.read numbers them again.'}];
    }
    if (!rec.el.isConnected) {
      return [null, {ok: false, code: 'NO_SUCH_ITEM', hint: 'The page changed: browser.read numbers them again.'}];
    }
    return [rec, null];
  }

  function item(req) {
    const [rec, err] = record(req.n);
    if (err) return err;
    return {ok: true, n: Number(req.n), kind: rec.kind, label: label(rec.el, rec.kind), href: rec.href, ...own(rec.el, rec.kind),
            ...(rec.kind === 'field' ? {type: fieldType(rec.el)} : {}),
            ...(typable(rec.el) && sensitive(rec.el) ? {sensitive: true} : {})};
  }

  const YES = /^(yes|y|true|on|1|checked|check|tick|si|sí|oui|ja|marcar|marcado)$/i;

  function fire(e) {
    e.dispatchEvent(new Event('input', {bubbles: true}));
    e.dispatchEvent(new Event('change', {bubbles: true}));
  }

  function fill(req) {
    const [rec, err] = record(req.n);
    if (err) return err;
    const e = rec.el, text = str(req.text);
    if (rec.kind !== 'field') return {ok: false, code: 'NOT_A_FIELD', hint: 'Only fields are written in: browser.press presses a button.'};
    if (sensitive(e)) {
      return {ok: false, code: 'SENSITIVE_FIELD',
              hint: 'Passwords, codes and card numbers are typed only by the user, in the window: tell them so.'};
    }
    if (e.disabled || e.readOnly) return {ok: false, code: 'READ_ONLY', hint: 'That field cannot be written in.'};
    const tag = tagOf(e), type = fieldType(e), lab = fieldLabel(e);
    if (type === 'file') return {ok: false, code: 'NOT_A_TEXT_FIELD', hint: 'A file is chosen by the user in the window.'};
    if (tag === 'select') {
      const opts = Array.from(e.options);
      const want = fold(clean(text, 200));
      const o = opts.find(x => fold(clean(x.text, 200)) === want || fold(str(x.value)) === want) ||
                opts.find(x => fold(clean(x.text, 200)).startsWith(want)) ||
                opts.find(x => want && fold(clean(x.text, 200)).includes(want));
      if (!o) {
        return {ok: false, code: 'NO_SUCH_OPTION', hint: 'The options are: ' +
                opts.slice(0, 15).map(x => clean(x.text, 40)).join(', ')};
      }
      e.value = o.value;
      state.written.add(e);
      fire(e);
      return {ok: true, n: Number(req.n), label: lab, chose: clean(o.text, 60)};
    }
    if (type === 'checkbox' || type === 'radio') {
      const on = YES.test(text.trim());
      if (e.checked !== on) e.click();
      state.written.add(e);
      return {ok: true, n: Number(req.n), label: lab, chose: on ? 'checked' : 'not checked'};
    }
    e.focus();
    if (tag === 'input') inputValue.set.call(e, text);
    else if (tag === 'textarea') areaValue.set.call(e, text);
    else e.textContent = text;
    state.written.add(e);
    fire(e);
    return {ok: true, n: Number(req.n), label: lab};
  }

  // What a press would do: a link, a button, or a button that sends its form (where, how, every field that goes).
  // whole: every field with its whole value (what a ticket is bound to); else the preview (FIELDS_LISTED fields,
  // values whole up to VALUE_SHOWN characters, longer ones by their length, and how many fields there are in all)
  function describe(e, rec, whole) {
    const href = attr(e, 'href').trim();
    const p = {kind: 'button', label: label(e, rec.kind), ...own(e, rec.kind)};
    if (rec.kind === 'link' && href && !/^(#|javascript:)/i.test(href)) {
      p.kind = 'link';
      p.href = rec.href || str(e.href);
      return p;
    }
    const tag = tagOf(e), form = (tag === 'button' || tag === 'input') ? e.form : null;
    const type = (attr(e, 'type') || (tag === 'button' ? 'submit' : '')).toLowerCase();
    if (form && (tag === 'button' ? type === 'submit' : ['submit', 'image'].includes(type))) {
      p.kind = 'submit';
      p.action = e.hasAttribute('formaction') ? str(e.formAction) : str(formAction.call(form));
      p.method = (attr(e, 'formmethod') || attr(form, 'method') || 'get').toLowerCase();
      const all = fields(form, e, whole);
      p.fields_total = all.length;
      p.fields = whole ? all : all.slice(0, FIELDS_LISTED);
    }
    return p;
  }

  function fields(form, submitter, whole) {
    const out = [];
    for (const f of Array.from(formElements.call(form))) {
      const name = attr(f, 'name'), type = fieldType(f), tag = tagOf(f);
      if (!name || f.disabled || tag === 'fieldset' || tag === 'output' || tag === 'object') continue;
      if (['submit', 'button', 'reset', 'image'].includes(type) && f !== submitter) continue;
      if ((type === 'checkbox' || type === 'radio') && !f.checked) continue;
      const entry = {name: whole ? str(name) : clean(name, 60), label: fieldLabel(f), hidden: type === 'hidden',
                     visible: type !== 'hidden' && visible(f), by_assistant: state.written.has(f)};
      if (sensitive(f)) {
        entry.sensitive = true;
        entry.filled = tag === 'input' ? inputValue.get.call(f) !== '' : true;  // (only whether it is empty)
      } else {
        const v = str(type === 'checkbox' || type === 'radio' ? (f.value || 'on') : valueOf(f));
        if (whole || v.length <= VALUE_SHOWN) entry.value = v;
        else entry.length = v.length;
      }
      if (card(f)) entry.card = true;
      out.push(entry);
    }
    return out;
  }

  function hex(nbytes) {
    const b = new Uint8Array(nbytes);
    crypto.getRandomValues(b);
    return Array.from(b, x => x.toString(16).padStart(2, '0')).join('');
  }

  function press(req) {
    const [rec, err] = record(req.n);
    if (err) return err;
    const e = rec.el, n = Number(req.n);
    if (rec.kind === 'field' && !['checkbox', 'radio'].includes(fieldType(e))) {
      return {ok: false, code: 'NOT_A_BUTTON', hint: 'That is a field: browser.fill writes in it.'};
    }
    const p = describe(e, rec);
    const now = Date.now();
    if (!req.ticket) {
      for (const [t, v] of state.tickets) if (v.expires < now) state.tickets.delete(t);
      while (state.tickets.size >= 20) state.tickets.delete(state.tickets.keys().next().value);
      const ticket = hex(16);
      state.tickets.set(ticket, {n, el: e, seen: JSON.stringify(describe(e, rec, true)), expires: now + TICKET_LIFE});
      return {ok: true, preview: p, ticket};
    }
    const t = state.tickets.get(str(req.ticket));
    state.tickets.delete(str(req.ticket));
    if (!t || t.n !== n || t.el !== e || t.expires < now) {
      return {ok: false, code: 'STALE_TICKET', hint: 'Look at the button again: browser.press.'};
    }
    // What is pressed is what was shown: the same button, the same form, the same fields and values
    if (JSON.stringify(describe(e, rec, true)) !== t.seen) {
      return {ok: false, code: 'PAGE_CHANGED', hint: 'The button or its form changed since it was shown: nothing was pressed.'};
    }
    if (p.kind === 'submit' && typeof e.form.requestSubmit === 'function') e.form.requestSubmit(e);
    else e.click();
    return {ok: true, n, label: p.label};
  }

  // --- The password vault's autofill (docs/PASSWORDS-PLAN.md in OSYR) ---------------------------------------
  // Only the vault asks for these (the browser's link takes them from its private control socket, which no page
  // sees), and only in this, the main frame: the reader is never put in an iframe, so a password never goes into
  // one. `login` finds the sign-in form and gives a ticket bound to its two fields and to this page's origin;
  // `autofill` writes the user name and the password into those same fields, if the ticket, the origin and the
  // fields are still what they were. The password is never read back nor put in an answer.
  const LOGIN_LIFE = 120000;  // ms: the person's key in the vault's window comes in this time
  const TEXTLIKE = ['text', 'email', 'tel', ''];

  function usable(e) {
    return e && e.isConnected && !e.disabled && !e.readOnly && visible(e);
  }

  function loginFields() {
    const all = Array.from(document.querySelectorAll('input[type=password i]')).filter(usable);
    const current = all.filter(e => attr(e, 'autocomplete').toLowerCase() !== 'new-password');
    const pw = current[0];
    if (!pw) return null;
    const scope = pw.form ? Array.from(formElements.call(pw.form)) : Array.from(document.querySelectorAll('input'));
    const before = scope.slice(0, Math.max(0, scope.indexOf(pw)))
      .filter(e => tagOf(e) === 'input' && TEXTLIKE.includes(str(e.type).toLowerCase()) && usable(e) &&
                   !SENSITIVE.apply(null, words(e)));
    const named = before.filter(e => /^(username|email)$/i.test(attr(e, 'autocomplete')));
    const user = named.length ? named[named.length - 1] : (before.length ? before[before.length - 1] : null);
    return {pw, user};
  }

  function login(req) {
    if (window.top !== window) return {ok: false, code: 'NOT_MAIN_FRAME', hint: 'Only the main page is filled.'};
    const f = loginFields();
    if (!f) return {ok: false, code: 'NO_LOGIN_FORM', hint: 'This page has no password field to fill.'};
    const now = Date.now();
    for (const [t, v] of state.logins) if (v.expires < now) state.logins.delete(t);
    while (state.logins.size >= 5) state.logins.delete(state.logins.keys().next().value);
    const ticket = hex(16);
    state.logins.set(ticket, {pw: f.pw, user: f.user, origin: location.origin, expires: now + LOGIN_LIFE});
    return {ok: true, origin: location.origin, url: location.href, ticket, has_user: !!f.user,
            user_label: f.user ? fieldLabel(f.user) : '', password_label: fieldLabel(f.pw)};
  }

  function autofill(req) {
    const t = state.logins.get(str(req.ticket));
    state.logins.delete(str(req.ticket));
    const now = Date.now();
    if (!t || t.expires < now) return {ok: false, code: 'STALE_TICKET', hint: 'The sign-in form was looked at too long ago.'};
    if (window.top !== window || location.origin !== t.origin || str(req.origin) !== t.origin) {
      return {ok: false, code: 'ORIGIN_CHANGED', hint: 'The page is not on the same site any more: nothing filled.'};
    }
    if (!usable(t.pw) || str(t.pw.type).toLowerCase() !== 'password') {
      return {ok: false, code: 'PAGE_CHANGED', hint: 'The password field changed: nothing filled.'};
    }
    let userFilled = false;
    const user = str(req.user);
    if (t.user && user && usable(t.user)) {
      t.user.focus();
      inputValue.set.call(t.user, user);
      fire(t.user);
      userFilled = true;
    }
    state.vaulted.add(t.pw);
    const secret = str(req.password);
    if (secret && !state.secrets.includes(secret)) state.secrets = state.secrets.concat([secret]).slice(-20);
    t.pw.focus();
    inputValue.set.call(t.pw, str(req.password));
    fire(t.pw);
    // (for `kept`, asked once by the other browser's content script after the page's handlers ran)
    state.lastFill = {pw: t.pw, pwValue: secret, user: userFilled ? t.user : null, userValue: user};
    return {ok: true, user_filled: userFilled};
  }

  // Whether both fields of the last autofill still hold what it wrote (the page may throw away a value it did not see
  // typed). Asked once; the values are not given, only yes or no.
  function kept() {
    const f = state.lastFill;
    state.lastFill = null;
    if (!f) return {ok: false, code: 'NOT_ASKED', hint: 'No fill to check.'};
    const same = (e, v) => !!e && e.isConnected && inputValue.get.call(e) === v;
    if (same(f.pw, f.pwValue) && (!f.user || same(f.user, f.userValue))) return {ok: true, kept: true};
    return {ok: false, code: 'NOT_KEPT', hint: 'The page did not keep what was written.'};
  }

  // Every copy of a filled password, whole or a piece of PIECE characters or more, in any case, is replaced by
  // HIDDEN in every answer, for the life of the document: the page's own script may copy it into a text field (a
  // "show password" eye), a hidden field or its text. (The browser's link does the same again, in Python.)
  const PIECE = 4, HIDDEN = '[hidden]';

  function hideIn(text) {
    if (!state.secrets.length || !text) return text;
    let low = text.toLowerCase();
    if (low.length !== text.length) low = text;
    const spans = [];
    for (const s of state.secrets) {
      const sl = s.toLowerCase().length === s.length ? s.toLowerCase() : s;
      const size = Math.min(sl.length, PIECE);
      for (let i = 0; i + size <= sl.length; i++) {
        const piece = sl.slice(i, i + size);
        for (let at = low.indexOf(piece); at >= 0; at = low.indexOf(piece, at + 1)) spans.push([at, at + size]);
      }
    }
    if (!spans.length) return text;
    spans.sort((a, b) => a[0] - b[0]);
    let out = '', last = 0, start = spans[0][0], end = spans[0][1];
    for (const [a, b] of spans.slice(1)) {
      if (a <= end) { end = Math.max(end, b); continue; }
      out += text.slice(last, start) + HIDDEN;
      last = end; start = a; end = b;
    }
    return out + text.slice(last, start) + HIDDEN + text.slice(end);
  }

  function hideAll(v) {
    if (!state.secrets.length) return v;
    if (typeof v === 'string') return hideIn(v);
    if (Array.isArray(v)) return v.map(hideAll);
    if (v && typeof v === 'object') {
      const o = {};
      for (const k of Object.keys(v)) o[hideIn(k)] = hideAll(v[k]);
      return o;
    }
    return v;
  }

  // Whether a password the vault filled can be seen on the page now: its field shown as text (the eye), or a copy
  // of it in a field or in the text. The vault asks before the screen is looked at (osyr's look tool).
  function revealed() {
    if (!state.secrets.length) return {ok: true, revealed: false};
    for (const e of document.querySelectorAll('input, textarea')) {
      if (!visible(e)) continue;
      if (state.vaulted.has(e) && str(e.type).toLowerCase() !== 'password') return {ok: true, revealed: true};
      if (str(e.type).toLowerCase() !== 'password') {
        const v = tagOf(e) === 'input' ? inputValue.get.call(e) : areaValue.get.call(e);
        if (hideIn(str(v)) !== str(v)) return {ok: true, revealed: true};
      }
    }
    const text = str(document.body ? document.body.innerText : '');
    return {ok: true, revealed: hideIn(text) !== text};
  }

  function go(req) {
    const url = str(req.url);
    if (!/^https?:\/\//i.test(url)) return {ok: false, code: 'BAD_ADDRESS', hint: 'Only http:// and https:// addresses.'};
    location.assign(url);
    return {ok: true};
  }

  const OPS = {
    hello, url: hello, title: hello, read, find, item, fill, press, go, login, autofill, kept, revealed,
    back: () => { history.back(); return {ok: true}; },
    forward: () => { history.forward(); return {ok: true}; },
    reload: () => { location.reload(); return {ok: true}; },
  };

  function handleLine(line) {
    let req;
    try { req = JSON.parse(str(line)); } catch (e) { req = null; }
    let out;
    if (!req || typeof req !== 'object' || !Object.prototype.hasOwnProperty.call(OPS, str(req.op))) {
      out = {ok: false, code: 'BAD_REQUEST', hint: 'Unknown request.'};
    } else {
      try { out = OPS[req.op](req); } catch (e) {
        // (an autofill's error says nothing of what it was given)
        out = {ok: false, code: 'PAGE_ERROR', hint: req.op === 'autofill' ? 'The fill failed.' : clean(e && e.message, 200)};
      }
    }
    // A field written by the assistant or filled by the vault is work not sent yet: the tab is kept awake (14.12)
    if (out && out.ok === true && (req.op === 'fill' || req.op === 'autofill') && typeof TOUCHED === 'function') {
      try { TOUCHED(); } catch (e) { /* (the tab may still sleep: nothing else changes) */ }
    }
    // (the page's origin with every answer, after the hiding, which could cut a piece of it: the browser's link
    // marks the answers of a site the vault filled)
    const said = hideAll(out);
    if (said && typeof said === 'object') said.origin = location.origin;
    return JSON.stringify(said);
  }

  Object.defineProperty(globalThis, '__falken', {value: Object.freeze({handleLine}), writable: false,
                                                 configurable: false, enumerable: false});
})();
