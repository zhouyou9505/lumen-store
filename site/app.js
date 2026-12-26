/* Lumen Store 官网交互：移动导航、复制命令、截图切换与灯箱、滚动显现 */
(function () {
  "use strict";

  var doc = document;

  function $(sel, root) {
    return (root || doc).querySelector(sel);
  }

  function $all(sel, root) {
    return Array.prototype.slice.call((root || doc).querySelectorAll(sel));
  }

  /* ── toast ── */
  var toastEl = $("#toast");
  var toastTimer = null;
  function toast(message) {
    if (!toastEl) return;
    toastEl.textContent = message;
    toastEl.classList.add("is-show");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(function () {
      toastEl.classList.remove("is-show");
    }, 1900);
  }

  /* ── header shadow ── */
  var header = $(".site-header");
  function onScroll() {
    if (!header) return;
    header.classList.toggle("is-scrolled", window.scrollY > 8);
  }
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();

  /* ── mobile navigation ── */
  var navToggle = $(".nav-toggle");
  var mobileMenu = $("#mobile-menu");
  function closeMenu() {
    if (!mobileMenu || !navToggle) return;
    mobileMenu.classList.remove("is-open");
    navToggle.setAttribute("aria-expanded", "false");
  }
  if (navToggle && mobileMenu) {
    navToggle.addEventListener("click", function () {
      var open = mobileMenu.classList.toggle("is-open");
      navToggle.setAttribute("aria-expanded", open ? "true" : "false");
    });
    $all("a", mobileMenu).forEach(function (link) {
      link.addEventListener("click", closeMenu);
    });
    doc.addEventListener("keydown", function (event) {
      if (event.key === "Escape") closeMenu();
    });
  }

  /* ── copy buttons ── */
  function legacyCopy(text) {
    var area = doc.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    doc.body.appendChild(area);
    area.select();
    var ok = false;
    try {
      ok = doc.execCommand("copy");
    } catch (err) {
      ok = false;
    }
    doc.body.removeChild(area);
    return ok;
  }

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text).then(
        function () {
          return true;
        },
        function () {
          return legacyCopy(text);
        }
      );
    }
    return Promise.resolve(legacyCopy(text));
  }

  function flash(button) {
    var label = $("span", button);
    if (!button.dataset.originalLabel && label) {
      button.dataset.originalLabel = label.textContent;
    }
    button.classList.add("is-done");
    if (label) label.textContent = "已复制";
    window.setTimeout(function () {
      button.classList.remove("is-done");
      if (label && button.dataset.originalLabel) label.textContent = button.dataset.originalLabel;
    }, 1600);
  }

  doc.addEventListener("click", function (event) {
    var button = event.target.closest ? event.target.closest("[data-copy]") : null;
    if (!button) return;
    var text = button.getAttribute("data-copy");
    if (!text) return;
    event.preventDefault();
    copyText(text).then(function (ok) {
      if (ok) {
        flash(button);
        toast("命令已复制到剪贴板");
      } else {
        toast("复制失败，请手动选择文本复制");
      }
    });
  });

  /* ── screenshot tabs ── */
  var tabs = $all(".shot-tab");
  var panels = $all(".shot-panel");
  function selectShot(name) {
    tabs.forEach(function (tab) {
      var active = tab.getAttribute("data-shot") === name;
      tab.setAttribute("aria-selected", active ? "true" : "false");
      tab.setAttribute("tabindex", active ? "0" : "-1");
    });
    panels.forEach(function (panel) {
      var active = panel.getAttribute("data-panel") === name;
      if (active) {
        panel.removeAttribute("hidden");
      } else {
        panel.setAttribute("hidden", "");
      }
    });
  }
  if (tabs.length) {
    tabs.forEach(function (tab, index) {
      tab.addEventListener("click", function () {
        selectShot(tab.getAttribute("data-shot"));
      });
      tab.addEventListener("keydown", function (event) {
        if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
        event.preventDefault();
        var next = (index + (event.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length;
        tabs[next].focus();
        selectShot(tabs[next].getAttribute("data-shot"));
      });
    });
  }

  /* ── lightbox ── */
  var dialog = $("#lightbox");
  var dialogImg = $("#lightbox-img");
  var dialogCap = $("#lightbox-cap");
  function openLightbox(src, alt, caption) {
    if (!dialog || typeof dialog.showModal !== "function") return;
    if (dialogImg) {
      dialogImg.src = src;
      dialogImg.alt = alt || "";
    }
    if (dialogCap) dialogCap.textContent = caption || alt || "";
    dialog.showModal();
  }
  doc.addEventListener("click", function (event) {
    var trigger = event.target.closest ? event.target.closest("[data-zoom]") : null;
    if (!trigger) return;
    openLightbox(trigger.getAttribute("data-zoom"), trigger.getAttribute("data-alt"), trigger.getAttribute("data-caption"));
  });
  if (dialog) {
    dialog.addEventListener("click", function (event) {
      if (event.target === dialog) dialog.close();
    });
    var closer = $(".lightbox-close", dialog);
    if (closer) closer.addEventListener("click", function () { dialog.close(); });
  }

  /* ── reveal on scroll ── */
  var revealEls = $all(".reveal");
  if ("IntersectionObserver" in window && revealEls.length) {
    var observer = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-in");
            observer.unobserve(entry.target);
          }
        });
      },
      { rootMargin: "0px 0px -8% 0px", threshold: 0.08 }
    );
    revealEls.forEach(function (el) {
      observer.observe(el);
    });
  } else {
    revealEls.forEach(function (el) {
      el.classList.add("is-in");
    });
  }

  /* ── current year ── */
  $all("[data-year]").forEach(function (el) {
    el.textContent = String(new Date().getFullYear());
  });
})();
