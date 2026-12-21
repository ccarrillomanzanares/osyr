// The fields the reader never reads and the assistant never writes, for the other browser's content script: a port
// of the Falken browser's policy.c (package/falken-browser-ext/src/policy.c), which cog's extension gives reader.js
// as __falkenSensitive and __falkenCard. Here they are plain JavaScript in the content script's own world.
//
// It works on the UTF-8 bytes of each text, byte for byte as policy.c does (the C side gets the strings as UTF-8
// from JavaScriptCore, cut at a NUL as a C string is), so the two decide alike: tests/otherbrowser_b_cases.py runs
// both on the same inputs (every case of test_policy.c and generated ones) and compares.
(function (root) {
  'use strict';
  const B_SECRET = 0x01, B_CSEC = 0x02, B_CWEAK = 0x04, B_CINFO = 0x08, B_CODE = 0x10, B_EXCL = 0x20, B_OTPAC = 0x40;
  const NORM_MAX = 8192, PART_MAX = 64;

  const WORDS = [
    ['otp', B_SECRET], ['totp', B_SECRET], ['hotp', B_SECRET], ['pin', B_SECRET | B_CODE], ['pwd', B_SECRET],
    ['pw', B_SECRET], ['2fa', B_SECRET], ['mfa', B_SECRET], ['tan', B_SECRET], ['mdp', B_SECRET],
    ['cvc', B_CSEC], ['cvv', B_CSEC], ['cvn', B_CSEC], ['cvc2', B_CSEC], ['cvv2', B_CSEC], ['csc', B_CSEC],
    ['iban', B_CSEC],
    ['carte', B_CWEAK], ['carta', B_CWEAK], ['card', B_CWEAK], ['pan', B_CWEAK],
    ['exp', B_CINFO], ['expiry', B_CINFO], ['expiration', B_CINFO], ['expires', B_CINFO], ['caducidad', B_CINFO],
    ['vencimiento', B_CINFO], ['titular', B_CINFO], ['titulaire', B_CINFO],
    ['code', B_CODE], ['codigo', B_CODE], ['token', B_CODE], ['codice', B_CODE], ['clave', B_CODE],
    ['kode', B_CODE],
    ['postal', B_EXCL], ['zip', B_EXCL], ['postcode', B_EXCL], ['codigopostal', B_EXCL], ['codepostal', B_EXCL],
    ['postleitzahl', B_EXCL], ['plz', B_EXCL], ['cp', B_EXCL],
    ['promo', B_EXCL], ['promotional', B_EXCL], ['promocional', B_EXCL], ['coupon', B_EXCL], ['cupon', B_EXCL],
    ['discount', B_EXCL], ['descuento', B_EXCL], ['voucher', B_EXCL], ['rabatt', B_EXCL], ['gutschein', B_EXCL],
    ['country', B_EXCL], ['area', B_EXCL], ['dial', B_EXCL], ['prefijo', B_EXCL], ['prefix', B_EXCL],
    ['indicativo', B_EXCL]];

  const PARTS = [
    ['password', B_SECRET], ['passwd', B_SECRET], ['passcode', B_SECRET], ['passphrase', B_SECRET],
    ['passwort', B_SECRET], ['kennwort', B_SECRET], ['contrasena', B_SECRET], ['clavedeacceso', B_SECRET],
    ['clavedefirma', B_SECRET], ['clavesecreta', B_SECRET], ['clavepersonal', B_SECRET], ['motdepasse', B_SECRET],
    ['onetime', B_SECRET], ['otpcode', B_SECRET], ['verificationcode', B_SECRET], ['securitycode', B_SECRET],
    ['authcode', B_SECRET], ['authenticationcode', B_SECRET], ['2facode', B_SECRET], ['smscode', B_SECRET],
    ['codigodeverificacion', B_SECRET], ['codigodeseguridad', B_SECRET], ['codedeverification', B_SECRET],
    ['bestatigungscode', B_SECRET], ['securecode', B_SECRET], ['pinnumber', B_SECRET],
    ['cardnumber', B_CSEC], ['cardnum', B_CSEC], ['cardno', B_CSEC], ['creditcard', B_CSEC],
    ['debitcard', B_CSEC], ['ccnumber', B_CSEC], ['ccnum', B_CSEC], ['cardverification', B_CSEC],
    ['cardsecurity', B_CSEC], ['cardcode', B_CSEC], ['numerodetarjeta', B_CSEC], ['numerotarjeta', B_CSEC],
    ['tarjetadecredito', B_CSEC], ['tarjetadedebito', B_CSEC], ['numerodecarte', B_CSEC],
    ['kartennummer', B_CSEC], ['iban', B_CSEC],
    ['tarjeta', B_CWEAK], ['delatarjeta', B_CWEAK],
    ['cardholder', B_CINFO], ['nameoncard', B_CINFO], ['cardname', B_CINFO], ['cardexp', B_CINFO],
    ['expirydate', B_CINFO], ['expirationdate', B_CINFO], ['expiry', B_CINFO], ['expiration', B_CINFO],
    ['caducidad', B_CINFO], ['vencimiento', B_CINFO], ['titular', B_CINFO], ['titulaire', B_CINFO],
    ['titolare', B_CINFO], ['intestatario', B_CINFO], ['karteninhaber', B_CINFO], ['ablaufdatum', B_CINFO],
    ['gultigbis', B_CINFO], ['gueltigbis', B_CINFO], ['validthru', B_CINFO], ['validuntil', B_CINFO],
    ['nomsurlacarte', B_CINFO], ['nombreenlatarjeta', B_CINFO], ['nombredelatarjeta', B_CINFO],
    ['codigopostal', B_EXCL], ['codepostal', B_EXCL], ['postalcode', B_EXCL], ['zipcode', B_EXCL],
    ['postcode', B_EXCL], ['postleitzahl', B_EXCL], ['promocode', B_EXCL], ['couponcode', B_EXCL],
    ['discountcode', B_EXCL], ['vouchercode', B_EXCL], ['countrycode', B_EXCL], ['areacode', B_EXCL],
    ['dialcode', B_EXCL]];

  // (the C library's character classes in the C locale, on one byte)
  const isDigit = c => c >= 0x30 && c <= 0x39;
  const isUpper = c => c >= 0x41 && c <= 0x5a;
  const isLower = c => c >= 0x61 && c <= 0x7a;
  const isAlnum = c => isDigit(c) || isUpper(c) || isLower(c);
  const isSpace = c => c === 0x20 || (c >= 0x09 && c <= 0x0d);
  const lower = c => isUpper(c) ? c + 32 : c;

  // The bytes of a text as the C side gets them: null for null or undefined, UTF-8, cut at the first NUL, and a
  // 0 at the end (the C string's end). A lone surrogate is written as U+FFFD.
  function cstr(s) {
    if (s === null || s === undefined) return null;
    s = String(s);
    const out = [];
    for (let i = 0; i < s.length; i++) {
      let c = s.charCodeAt(i);
      if (c >= 0xd800 && c <= 0xdbff && i + 1 < s.length) {
        const d = s.charCodeAt(i + 1);
        if (d >= 0xdc00 && d <= 0xdfff) {
          c = 0x10000 + ((c - 0xd800) << 10) + (d - 0xdc00);
          i++;
        }
      }
      if (c >= 0xd800 && c <= 0xdfff) c = 0xfffd;
      if (c === 0) break;
      if (c < 0x80) out.push(c);
      else if (c < 0x800) out.push(0xc0 | (c >> 6), 0x80 | (c & 63));
      else if (c < 0x10000) out.push(0xe0 | (c >> 12), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
      else out.push(0xf0 | (c >> 18), 0x80 | ((c >> 12) & 63), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63));
    }
    out.push(0);
    return out;
  }

  const text = (bytes, from, to) => { let s = ''; for (let i = from; i < to; i++) s += String.fromCharCode(bytes[i]); return s; };

  function foldC3(c) {
    if (c === 0xb1 || c === 0x91) return 0x6e;                                    // n
    if (c === 0xb3 || c === 0x93 || c === 0xb6 || c === 0x96) return 0x6f;        // o
    if (c === 0xa1 || c === 0x81 || c === 0xa0 || c === 0xa4 || c === 0x84) return 0x61;
    if (c === 0xa9 || c === 0x89 || c === 0xa8 || c === 0xaa) return 0x65;
    if (c === 0xad || c === 0x8d) return 0x69;
    if (c === 0xba || c === 0x9a || c === 0xbc || c === 0x9c) return 0x75;
    return 0;
  }

  // squeeze_step: from b[st.p], at most cap bytes into out from out[at]; moves st.p on; returns how many
  function squeezeStep(b, st, out, at, cap) {
    let p = st.p, o = 0;
    while (b[p] && o < cap) {
      const plain = (b[p] === 0xc3 && b[p + 1]) ? foldC3(b[p + 1]) : 0;
      if (plain) {
        out[at + o++] = plain;
        p += 2;
        continue;
      }
      if (isAlnum(b[p]) || b[p] >= 0x80) out[at + o++] = lower(b[p]);
      p++;
    }
    st.p = p;
    return o;
  }

  // each_word
  function eachWord(b, fn) {
    if (!b) return;
    const w = [];
    let n = 0, over = false, prev = 0;
    for (let p = 0; ; p++) {
      let ch = 0, alnum = false, upper = false;
      if (b[p] === 0xc3 && b[p + 1] && foldC3(b[p + 1])) {
        ch = foldC3(b[p + 1]);
        alnum = true;
        p++;
      } else if (b[p] && (isAlnum(b[p]) || b[p] >= 0x80)) {
        ch = lower(b[p]);
        upper = isUpper(b[p]);
        alnum = true;
      }
      if (!alnum || (upper && (n > 0 || over) && isLower(prev))) {
        if (n && !over) fn(text(w, 0, n));
        n = 0;
        over = false;
        if (!b[p]) return;
      }
      if (alnum) {
        if (n + 1 < PART_MAX) w[n++] = ch;
        else over = true;
      }
      prev = (alnum && !isAlnum(b[p])) ? ch : b[p];
    }
  }

  function wordBits(word) {
    let bits = 0;
    for (const [t, v] of WORDS) if (t === word) bits |= v;
    return bits;
  }

  // part_bits: the squeezed text in windows of NORM_MAX that overlap by PART_MAX
  function partBits(b) {
    let bits = 0;
    if (!b) return 0;
    const buf = new Array(NORM_MAX);
    const st = {p: 0};
    let keep = 0;
    for (;;) {
      const len = keep + squeezeStep(b, st, buf, keep, NORM_MAX - keep);
      const s = text(buf, 0, len);
      for (const [t, v] of PARTS) if (s.indexOf(t) >= 0) bits |= v;
      if (!b[st.p]) return bits;
      keep = PART_MAX;
      for (let i = 0; i < keep; i++) buf[i] = buf[len - keep + i];
    }
  }

  function autocompleteBits(b) {
    let bits = 0;
    if (!b) return 0;
    const t = [];
    let n = 0, over = false;
    for (let p = 0; ; p++) {
      if (!b[p] || isSpace(b[p])) {
        if (n && !over) {
          const s = text(t, 0, n);
          if (s === 'one-time-code') bits |= B_SECRET | B_OTPAC;
          else if (s === 'current-password' || s === 'new-password') bits |= B_SECRET;
          else if (s === 'cc-name' || s === 'cc-given-name' || s === 'cc-additional-name' || s === 'cc-family-name' ||
                   s.slice(0, 6) === 'cc-exp') bits |= B_CINFO;
          else if (s.slice(0, 3) === 'cc-') bits |= B_CSEC;
          else if (s === 'postal-code' || s.slice(0, 3) === 'tel') bits |= B_EXCL;
        }
        n = 0;
        over = false;
        if (!b[p]) return bits;
        continue;
      }
      if (n + 1 < 64) t[n++] = lower(b[p]);
      else over = true;
    }
  }

  function parseMaxlength(b) {
    if (!b || !b[0]) return -1;
    let v = 0;
    for (let p = 0; b[p]; p++) {
      if (!isDigit(b[p])) return -1;
      if (v < 100000000) v = v * 10 + (b[p] - 0x30);
    }
    return v;
  }

  // strcasecmp(a, word) === 0, word in lower case ASCII
  function same(b, word) {
    if (!b) return false;
    const n = b.length - 1;
    if (n !== word.length) return false;
    for (let i = 0; i < n; i++) if (lower(b[i]) !== word.charCodeAt(i)) return false;
    return true;
  }

  function fieldBits(ac, texts) {
    let bits = autocompleteBits(ac);
    for (const t of texts) {
      eachWord(t, w => { bits |= wordBits(w); });
      bits |= partBits(t);
    }
    return bits;
  }

  function sensitive(type, autocomplete, name, id, placeholder, label, inputmode, maxlength) {
    const tb = cstr(type);
    if (same(tb, 'password')) return true;
    const bits = fieldBits(cstr(autocomplete), [cstr(name), cstr(id), cstr(placeholder), cstr(label)]);
    if (bits & (B_SECRET | B_CSEC)) return true;
    if ((bits & B_CWEAK) && !(bits & B_CINFO)) return true;
    if (bits & B_EXCL) return false;
    const ml = parseMaxlength(cstr(maxlength));
    const numeric = same(cstr(inputmode), 'numeric');
    if ((bits & B_CODE) && (numeric || (ml >= 1 && ml <= 8))) return true;
    const shortBox = ml >= 1 && ml <= 2;
    if (shortBox && (numeric || same(tb, 'number') || same(tb, 'tel'))) return true;
    return false;
  }

  function card(type, autocomplete, name, id, placeholder, label, inputmode, maxlength) {
    return (fieldBits(cstr(autocomplete), [cstr(name), cstr(id), cstr(placeholder), cstr(label)]) &
            (B_CSEC | B_CWEAK | B_CINFO)) !== 0;
  }

  const fixed = {writable: false, configurable: false, enumerable: false};
  Object.defineProperty(root, '__falkenSensitive', Object.assign({value: sensitive}, fixed));
  Object.defineProperty(root, '__falkenCard', Object.assign({value: card}, fixed));
})(globalThis);
