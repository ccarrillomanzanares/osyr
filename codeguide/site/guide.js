/* OSYR code guide — the only script: the search box, the language remembered, the map's captions.
   Every page works without it (the search box stays hidden). No network: the index is the language's search.js. */
(function () {
  "use strict";
  // The language the reader picked, for the next visit of the root page (index.html)
  document.querySelectorAll("a[data-lang]").forEach(function (a) {
    a.addEventListener("click", function () {
      try { localStorage.setItem("osyr-code-lang", a.getAttribute("data-lang")); } catch (e) { /* private mode */ }
    });
  });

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
