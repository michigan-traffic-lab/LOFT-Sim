(function () {
  "use strict";

  function setupNavigation() {
    var toggle = document.querySelector(".nav-toggle");
    var links = document.querySelector(".nav-links");
    if (!toggle || !links) return;
    toggle.addEventListener("click", function () {
      var open = links.classList.toggle("is-open");
      toggle.setAttribute("aria-expanded", String(open));
    });
    links.addEventListener("click", function (event) {
      if (!event.target.closest("a")) return;
      links.classList.remove("is-open");
      toggle.setAttribute("aria-expanded", "false");
    });
  }

  function setupLandingPage() {
    var landing = document.querySelector(".landing-main");
    var navLinks = Array.prototype.slice.call(document.querySelectorAll("[data-landing-nav]"));
    if (!landing || !navLinks.length) return;

    var sections = navLinks.map(function (link) {
      var id = link.getAttribute("href").slice(1);
      return document.getElementById(id);
    }).filter(Boolean);
    var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    function setActive(id) {
      navLinks.forEach(function (link) {
        var active = link.getAttribute("href") === "#" + id;
        link.classList.toggle("is-active", active);
        if (active) link.setAttribute("aria-current", "location");
        else link.removeAttribute("aria-current");
      });
    }

    var ticking = false;
    function updateActiveSection() {
      var marker = Math.min(window.innerHeight * 0.32, 280);
      var active = sections[0];
      sections.forEach(function (section) {
        if (section.getBoundingClientRect().top <= marker) active = section;
      });
      if (active) setActive(active.id);
      ticking = false;
    }

    function requestActiveUpdate() {
      if (ticking) return;
      ticking = true;
      window.requestAnimationFrame(updateActiveSection);
    }

    if (!sections.length) return;
    setActive(sections[0].id);
    window.addEventListener("scroll", requestActiveUpdate, { passive: true });
    window.addEventListener("resize", requestActiveUpdate);
    window.addEventListener("hashchange", requestActiveUpdate);
    requestActiveUpdate();

    if (reduceMotion || !("IntersectionObserver" in window)) {
      sections.forEach(function (section) { section.classList.add("is-revealed"); });
      return;
    }

    sections.forEach(function (section) { section.classList.add("is-reveal-pending"); });
    var revealObserver = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        entry.target.classList.toggle("is-revealed", entry.isIntersecting);
      });
    }, { rootMargin: "0px 0px -12% 0px", threshold: 0.08 });
    sections.forEach(function (section) { revealObserver.observe(section); });
  }

  function setupArchitectureTabs() {
    var buttons = Array.prototype.slice.call(document.querySelectorAll("[data-architecture-tab]"));
    var panels = Array.prototype.slice.call(document.querySelectorAll("[data-architecture-panel]"));
    if (!buttons.length || !panels.length) return;

    function activate(button) {
      var targetId = button.getAttribute("data-architecture-tab");
      buttons.forEach(function (item) {
        var active = item === button;
        item.classList.toggle("is-active", active);
        item.setAttribute("aria-selected", String(active));
        item.tabIndex = active ? 0 : -1;
      });
      panels.forEach(function (panel) {
        var active = panel.id === targetId;
        panel.hidden = !active;
        panel.classList.remove("is-visible");
        if (active) {
          window.requestAnimationFrame(function () {
            window.requestAnimationFrame(function () { panel.classList.add("is-visible"); });
          });
        }
      });
    }

    buttons.forEach(function (button, index) {
      button.addEventListener("click", function () { activate(button); });
      button.addEventListener("keydown", function (event) {
        var nextIndex;
        if (event.key === "ArrowRight") nextIndex = (index + 1) % buttons.length;
        else if (event.key === "ArrowLeft") nextIndex = (index - 1 + buttons.length) % buttons.length;
        else if (event.key === "Home") nextIndex = 0;
        else if (event.key === "End") nextIndex = buttons.length - 1;
        else return;
        event.preventDefault();
        activate(buttons[nextIndex]);
        buttons[nextIndex].focus();
      });
    });
  }

  function setupSectionNumbers() {
    if (document.body.classList.contains("landing-page")) return;
    var article = document.getElementById("docs-main");
    if (!article) return;

    var headings = Array.prototype.slice.call(article.querySelectorAll("h2[id]"))
      .filter(function (heading) {
        return !heading.closest(".docs-intro-section");
      });
    if (!headings.length) return;

    var allExplicitlyNumbered = headings.every(function (heading) {
      return /^\d+[.)]\s+/.test(heading.textContent.trim());
    });
    if (!allExplicitlyNumbered) return;

    headings.forEach(function (heading, index) {
      var rawTitle = heading.textContent.trim();
      var numberedTitle = rawTitle.match(/^(\d+)[.)]\s+(.+)$/);
      var number = allExplicitlyNumbered && numberedTitle
        ? numberedTitle[1]
        : String(index + 1);
      var title = numberedTitle ? numberedTitle[2] : rawTitle;
      var badge = document.createElement("span");
      badge.className = "docs-section-number";
      badge.setAttribute("aria-hidden", "true");
      badge.textContent = number;

      heading.textContent = "";
      heading.dataset.sectionTitle = title;
      heading.classList.add("has-section-number");
      heading.appendChild(badge);
      heading.appendChild(document.createTextNode(title));
    });
  }

  function setupToc() {
    var article = document.getElementById("docs-main");
    var target = document.getElementById("docs-toc-list");
    if (!article || !target) return;
    var headings = Array.prototype.slice.call(article.querySelectorAll("h2[id], h3[id]"));
    if (headings.length < 2) {
      var aside = target.closest(".docs-toc");
      if (aside) aside.classList.add("is-hidden");
      return;
    }
    var list = document.createElement("ul");
    headings.forEach(function (heading) {
      var item = document.createElement("li");
      var link = document.createElement("a");
      link.href = "#" + heading.id;
      link.textContent = heading.dataset.sectionTitle || heading.textContent;
      if (heading.tagName === "H3") item.className = "toc-h3";
      item.appendChild(link);
      list.appendChild(item);
    });
    target.appendChild(list);
    var links = target.querySelectorAll("a");
    var observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        links.forEach(function (link) { link.classList.remove("is-active"); });
        var active = target.querySelector('a[href="#' + entry.target.id + '"]');
        if (active) active.classList.add("is-active");
      });
    }, { rootMargin: "-90px 0px -65% 0px", threshold: 0 });
    headings.forEach(function (heading) { observer.observe(heading); });
  }

  function setupSearch() {
    var modal = document.getElementById("docs-search-modal");
    var input = document.getElementById("docs-search-input");
    var status = document.getElementById("docs-search-status");
    var results = document.getElementById("docs-search-results");
    var openButton = document.querySelector("[data-search-open]");
    var closeButtons = document.querySelectorAll("[data-search-close]");
    var indexPromise;
    if (!modal || !input || !status || !results || !openButton) return;

    function loadIndex() {
      if (!indexPromise) {
        indexPromise = fetch(window.LOFT_SEARCH_INDEX_URL, { credentials: "same-origin" })
          .then(function (response) {
            if (!response.ok) throw new Error("Search index unavailable");
            return response.json();
          });
      }
      return indexPromise;
    }

    function open() {
      modal.hidden = false;
      document.body.style.overflow = "hidden";
      loadIndex();
      window.setTimeout(function () { input.focus(); }, 0);
    }

    function close() {
      modal.hidden = true;
      document.body.style.overflow = "";
      openButton.focus();
    }

    function search() {
      var query = input.value.toLowerCase().trim();
      results.innerHTML = "";
      if (query.length < 2) {
        status.textContent = "Type at least two characters.";
        return;
      }
      status.textContent = "Searching...";
      loadIndex().then(function (items) {
        var tokens = query.split(/[^a-z0-9_./-]+/).filter(Boolean);
        var matches = items.map(function (item) {
          var title = String(item.title || "").toLowerCase();
          var content = String(item.content || "").toLowerCase();
          var score = title.indexOf(query) >= 0 ? 50 : 0;
          tokens.forEach(function (token) {
            if (title.indexOf(token) >= 0) score += 20;
            if (content.indexOf(token) >= 0) score += 4;
          });
          return { item: item, score: score };
        }).filter(function (match) { return match.score > 0; })
          .sort(function (a, b) { return b.score - a.score; }).slice(0, 10);

        status.textContent = matches.length ? matches.length + " matching page(s)" : "No pages matched.";
        matches.forEach(function (match) {
          var item = document.createElement("li");
          var link = document.createElement("a");
          var path = document.createElement("small");
          var summary = document.createElement("p");
          link.href = match.item.url;
          link.textContent = match.item.title;
          path.textContent = match.item.url;
          summary.textContent = String(match.item.content || "").slice(0, 180);
          item.appendChild(link);
          item.appendChild(path);
          item.appendChild(summary);
          results.appendChild(item);
        });
      }).catch(function () { status.textContent = "Search index could not be loaded."; });
    }

    openButton.addEventListener("click", open);
    closeButtons.forEach(function (button) { button.addEventListener("click", close); });
    input.addEventListener("input", search);
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && !modal.hidden) close();
      if (event.key === "/" && modal.hidden && !/input|textarea|select/i.test(document.activeElement.tagName)) {
        event.preventDefault();
        open();
      }
    });
  }

  function setupVideoFacade() {
    var buttons = document.querySelectorAll(".landing-video-facade[data-video-id]");
    Array.prototype.forEach.call(buttons, function (button) {
      button.addEventListener("click", function () {
        var id = button.getAttribute("data-video-id");
        var frame = document.createElement("iframe");
        frame.src = "https://www.youtube-nocookie.com/embed/" + encodeURIComponent(id) + "?autoplay=1&rel=0";
        frame.title = "LOFT-Sim platform demo";
        frame.setAttribute("allow", "accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share");
        frame.setAttribute("referrerpolicy", "strict-origin-when-cross-origin");
        frame.setAttribute("allowfullscreen", "");
        button.parentNode.replaceChild(frame, button);
      });
    });
  }

  function setup() {
    setupNavigation();
    setupLandingPage();
    setupArchitectureTabs();
    setupVideoFacade();
    setupSectionNumbers();
    setupToc();
    setupSearch();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", setup);
  else setup();
})();
