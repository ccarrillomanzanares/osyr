/* OSYR code guide — the only script: the search box, the language and colour theme remembered, the map's captions.
   Every page works without it (the search box stays hidden). No network: the index is the language's search.js. */
(function () {
  "use strict";
  // The language the reader picked, for the next visit of the root page (index.html)
  document.querySelectorAll("a[data-lang]").forEach(function (a) {
    a.addEventListener("click", function () {
      try { localStorage.setItem("osyr-code-lang", a.getAttribute("data-lang")); } catch (e) { /* private mode */ }
    });
  });

  // The colour theme: the chooser (hidden without this script) sets and remembers html[data-theme]; "auto" removes
  // both, so the CSS follows the system. The head script applied the saved choice before the first paint.
  var pick = document.getElementById("theme-pick");
  if (pick) {
    var key = pick.getAttribute("data-key") || "osyr-code-theme";
    var colours = { dark: "#0c0f14", light: "#f0eee6", contrast: "#000000", classic: "#000000" };
    var saved = "auto";
    try { saved = localStorage.getItem(key) || "auto"; } catch (e) { /* private mode */ }
    if (!colours.hasOwnProperty(saved)) saved = "auto";
    pick.value = saved;
    pick.parentNode.hidden = false;
    pick.addEventListener("change", function () {
      var v = pick.value, root = document.documentElement;
      var tc = document.querySelectorAll('meta[name="theme-color"]');
      if (colours.hasOwnProperty(v)) {
        root.setAttribute("data-theme", v);
        for (var i = tc.length - 1; i > 0; i--) tc[i].parentNode.removeChild(tc[i]);
        tc[0].setAttribute("content", colours[v]); tc[0].removeAttribute("media");
      } else {
        root.removeAttribute("data-theme");
        // back to the system: the two media-bound tags are rebuilt (the head script may have removed one)
        for (var j = tc.length - 1; j > 0; j--) tc[j].parentNode.removeChild(tc[j]);
        tc[0].setAttribute("content", colours.light); tc[0].setAttribute("media", "(prefers-color-scheme: light)");
        var d = document.createElement("meta");
        d.setAttribute("name", "theme-color"); d.setAttribute("content", colours.dark);
        d.setAttribute("media", "(prefers-color-scheme: dark)");
        tc[0].parentNode.insertBefore(d, tc[0].nextSibling);
      }
      try {
        if (colours.hasOwnProperty(v)) localStorage.setItem(key, v); else localStorage.removeItem(key);
      } catch (e) { /* private mode */ }
    });
  }

  // The map: a box's summary under the map while it is pointed at or focused
  document.querySelectorAll("figure.map").forEach(function (fig) {
    var cap = fig.querySelector(".map-cap"), plain = cap ? cap.textContent : "";
    fig.querySelectorAll("a.box").forEach(function (box) {
      function show() { if (cap) cap.textContent = box.textContent + ": " + box.getAttribute("data-sum"); }
      function back() { if (cap) cap.textContent = plain; }
      box.addEventListener("mouseenter", show); box.addEventListener("focus", show);
      box.addEventListener("mouseleave", back); box.addEventListener("blur", back);
    });
  });

  // The search: titles, summaries and headings of this language's chapters
  var form = document.querySelector("form.search");
  if (!form) return;
  form.hidden = false;
  var input = form.querySelector("input"), out = form.querySelector(".results");
  var words = {};
  try { words = JSON.parse(form.getAttribute("data-strings") || "{}"); } catch (e) { words = {}; }
  var loading = false;

  function load(then) {
    if (window.GUIDE_INDEX) return then();
    if (loading) return;
    loading = true;
    var s = document.createElement("script");
    s.src = "search.js";
    s.onload = function () { loading = false; then(); };
    s.onerror = function () { loading = false; };
    document.head.appendChild(s);
  }
  function norm(t) {
    return String(t || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
  }
  function esc(t) {
    return String(t).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; });
  }
  function search() {
    var q = norm(input.value).trim();
    if (!q) { out.classList.remove("open"); out.innerHTML = ""; return; }
    var terms = q.split(/\s+/), hits = [];
    (window.GUIDE_INDEX || []).forEach(function (e) {
      var t = norm(e.t), all = t + " " + norm(e.s) + " " + norm((e.h || []).join(" "));
      if (terms.every(function (w) { return all.indexOf(w) >= 0; })) {
        var score = terms.filter(function (w) { return t.indexOf(w) >= 0; }).length;
        hits.push([score, e]);
      }
    });
    hits.sort(function (a, b) { return b[0] - a[0]; });
    if (!hits.length) {
      out.innerHTML = "<p>" + esc(words.search_none || "Nothing found.") + "</p>";
    } else {
      out.innerHTML = '<p class="vh">' + esc((words.search_count || "{n}").replace("{n}", hits.length)) + "</p><ul>" +
        hits.slice(0, 12).map(function (h) {
          return '<li><a href="' + esc(h[1].u) + '">' + esc(h[1].t) + "<small>" + esc(h[1].s) + "</small></a></li>";
        }).join("") + "</ul>";
    }
    out.classList.add("open");
  }
  input.addEventListener("focus", function () { load(function () {}); });
  input.addEventListener("input", function () { load(search); });
  input.addEventListener("keydown", function (ev) {
    if (ev.key === "Enter") {
      var first = out.querySelector("a");
      if (first) location.href = first.getAttribute("href");
    } else if (ev.key === "Escape") {
      input.value = ""; search();
    } else if (ev.key === "ArrowDown") {
      var a = out.querySelector("a");
      if (a) { ev.preventDefault(); a.focus(); }
    }
  });
  out.addEventListener("keydown", function (ev) {
    var links = Array.prototype.slice.call(out.querySelectorAll("a")), i = links.indexOf(document.activeElement);
    if (ev.key === "ArrowDown" && i < links.length - 1) { ev.preventDefault(); links[i + 1].focus(); }
    if (ev.key === "ArrowUp") { ev.preventDefault(); (i > 0 ? links[i - 1] : input).focus(); }
    if (ev.key === "Escape") { input.focus(); input.value = ""; search(); }
  });
  document.addEventListener("click", function (ev) {
    if (!form.contains(ev.target)) out.classList.remove("open");
  });
})();
