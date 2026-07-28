(function () {
  "use strict";

  var indexUrl = window.LOFT_SEARCH_INDEX_URL || "/search-index.json";
  var indexPromise = null;
  var searchIndex = [];

  function $(selector) {
    return document.querySelector(selector);
  }

  function normalize(value) {
    return String(value || "").toLowerCase().replace(/\s+/g, " ").trim();
  }

  function tokens(query) {
    return normalize(query).split(/[^a-z0-9_./-]+/).filter(function (token) {
      return token.length > 1;
    });
  }

  function loadIndex() {
    if (!indexPromise) {
      indexPromise = fetch(indexUrl, { credentials: "same-origin" })
        .then(function (response) {
          if (!response.ok) throw new Error("Search index unavailable");
          return response.json();
        })
        .then(function (items) {
          searchIndex = items.map(function (item) {
            var title = item.title || "";
            var url = item.url || "#";
            var content = item.content || "";
            return {
              title: title,
              url: url,
              content: content,
              haystack: normalize([title, url, content].join(" "))
            };
          });
          return searchIndex;
        });
    }
    return indexPromise;
  }

  function scoreItem(item, query, queryTokens) {
    var score = 0;
    var title = normalize(item.title);
    var url = normalize(item.url);
    var content = normalize(item.content);

    if (title === query) score += 140;
    if (title.indexOf(query) !== -1) score += 90;
    if (content.indexOf(query) !== -1) score += 30;
    if (url.indexOf(query) !== -1) score += 24;

    queryTokens.forEach(function (token) {
      if (title.indexOf(token) !== -1) score += 36;
      if (url.indexOf(token) !== -1) score += 16;
      if (content.indexOf(token) !== -1) score += 8;
    });

    return score;
  }

  function snippet(text, queryTokens) {
    var source = String(text || "").replace(/\s+/g, " ").trim();
    if (!source) return "";

    var lower = source.toLowerCase();
    var hit = -1;
    queryTokens.some(function (token) {
      hit = lower.indexOf(token);
      return hit !== -1;
    });

    var start = hit === -1 ? 0 : Math.max(0, hit - 90);
    var end = Math.min(source.length, start + 240);
    var result = source.slice(start, end);
    if (start > 0) result = "..." + result;
    if (end < source.length) result += "...";
    return result;
  }

  function clearResults(resultsEl) {
    while (resultsEl.firstChild) resultsEl.removeChild(resultsEl.firstChild);
  }

  function renderResults(resultsEl, statusEl, query, matches) {
    clearResults(resultsEl);

    if (!query) {
      statusEl.textContent = "Type at least two characters to search the documentation.";
      return;
    }

    if (!matches.length) {
      statusEl.textContent = "No pages matched your search.";
      return;
    }

    statusEl.textContent = matches.length === 1 ? "1 matching page" : matches.length + " matching pages";

    matches.slice(0, 10).forEach(function (match) {
      var li = document.createElement("li");
      var link = document.createElement("a");
      var path = document.createElement("span");
      var summary = document.createElement("p");

      link.href = match.item.url;
      link.textContent = match.item.title;
      path.className = "docs-search-path";
      path.textContent = match.item.url;
      summary.textContent = snippet(match.item.content, match.tokens);

      li.appendChild(link);
      li.appendChild(path);
      if (summary.textContent) li.appendChild(summary);
      resultsEl.appendChild(li);
    });
  }

  function runSearch(inputEl, resultsEl, statusEl) {
    var query = normalize(inputEl.value);
    var queryTokens = tokens(query);

    if (query.length < 2 || queryTokens.length === 0) {
      renderResults(resultsEl, statusEl, "", []);
      return;
    }

    statusEl.textContent = "Searching...";
    loadIndex()
      .then(function (items) {
        var matches = items
          .map(function (item) {
            return {
              item: item,
              tokens: queryTokens,
              score: scoreItem(item, query, queryTokens)
            };
          })
          .filter(function (match) {
            return match.score > 0;
          })
          .sort(function (a, b) {
            return b.score - a.score || a.item.title.localeCompare(b.item.title);
          });

        renderResults(resultsEl, statusEl, query, matches);
      })
      .catch(function () {
        clearResults(resultsEl);
        statusEl.textContent = "Search index could not be loaded.";
      });
  }

  function setupSearch() {
    var modal = $("#docs-search-modal");
    var input = $("#docs-search-input");
    var results = $("#docs-search-results");
    var status = $("#docs-search-status");
    var openButtons = document.querySelectorAll("[data-search-open]");
    var closeButtons = document.querySelectorAll("[data-search-close]");
    var previousFocus = null;

    if (!modal || !input || !results || !status) return;

    function openSearch() {
      previousFocus = document.activeElement;
      modal.hidden = false;
      document.body.classList.add("docs-search-open");
      openButtons.forEach(function (button) {
        button.setAttribute("aria-expanded", "true");
      });
      loadIndex();
      window.setTimeout(function () {
        input.focus();
        input.select();
      }, 0);
    }

    function closeSearch() {
      modal.hidden = true;
      document.body.classList.remove("docs-search-open");
      openButtons.forEach(function (button) {
        button.setAttribute("aria-expanded", "false");
      });
      if (previousFocus && previousFocus.focus) previousFocus.focus();
    }

    openButtons.forEach(function (button) {
      button.setAttribute("aria-expanded", "false");
      button.addEventListener("click", openSearch);
    });

    closeButtons.forEach(function (button) {
      button.addEventListener("click", closeSearch);
    });

    input.addEventListener("input", function () {
      runSearch(input, results, status);
    });

    document.addEventListener("keydown", function (event) {
      var active = document.activeElement;
      var isTyping = active && /^(input|textarea|select)$/i.test(active.tagName);

      if (event.key === "Escape" && !modal.hidden) {
        event.preventDefault();
        closeSearch();
        return;
      }

      if ((event.key === "/" || event.key.toLowerCase() === "s") && modal.hidden && !isTyping) {
        event.preventDefault();
        openSearch();
      }
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", setupSearch);
  } else {
    setupSearch();
  }
})();
