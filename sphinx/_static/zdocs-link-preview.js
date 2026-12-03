/*
 * Copyright (c) 2026 inovex GmbH
 *
 * SPDX-License-Identifier: Apache-2.0
 */

/*
 * A preview of the target of a link: when the pointer stays on a
 * cross-reference, a popup shows a copy of the target.
 *
 * - A section: its heading and its first blocks, without its sub-sections.
 * - A page (a link without #fragment): its title and its first blocks.
 * - A need card: the card.
 * - A glossary term (or another <dt>): the term and its definition.
 * - A rubric: the rubric and the element after it (often a table that has
 *   the rubric as its title).
 * - Another element (a figure, a table, a code block, a paragraph): the
 *   element with its caption.
 *
 * The link_preview extension gives the class zd-xref to the links that go to
 * a page that Sphinx made (need_cards also to a link to a need). The other
 * links (a Doxygen page, a file, a web site) get no popup, so no fetch. The
 * target page is fetched once and kept. A page opened as file:// cannot fetch
 * other pages; there only targets on the same page get a preview. A link to
 * another origin, a link to the element that holds the link, and a link to a
 * target that the page does not have get no popup.
 *
 * The popup is styled in zdocs-link-preview.css (.zd-preview) and, for a need
 * card, in zdocs-needs.css. The link_preview extension adds this file to each
 * page.
 */
(() => {
  "use strict";

  const SHOW_DELAY = 300; // ms the pointer stays on a link before the popup opens
  const HIDE_DELAY = 250; // ms to move the pointer from the link into the popup
  // link_preview (and need_cards) give this class to the links that get a popup.
  const LINKS = "a.zd-xref";
  // A link in these gets no popup: a popup, and the lists of links to pages.
  const NO_PREVIEW = ".zd-preview, nav, .toctree-wrapper, .contents, .wy-breadcrumbs, .rst-footer-buttons";
  const MAX_BLOCKS = 3; // blocks of a section after its heading
  const MAX_SUBSECTIONS = 8; // titles of sub-sections, for a section without blocks
  // An element that holds the empty <span id> at its start: docutils writes
  // each id of an element but the first one so.
  const HOLDERS = "section, div.section, figure, div.figure, table, div.literal-block-wrapper, div.math, dl";
  const INLINE = "span, a, em, strong, code, b, i, abbr, cite, sub, sup, kbd, var, mark, small";
  // The parts of a page that are too large for a preview.
  const PAGE = "body, main, [role=main], [itemprop=articleBody], div.body, div.document, div.rst-content";
  // Lists of links in a section: a section preview leaves them out.
  const NAVIGATION = ".toctree-wrapper, nav.contents, div.contents";

  const pages = new Map(); // page URL -> Promise<{doc, base} | null>
  let popup = null;
  let link = null; // the link the popup is for, or will be for
  let showTimer = 0;
  let hideTimer = 0;

  function pageUrl(url) {
    const u = new URL(url, location.href);
    u.hash = "";
    return u.href;
  }

  function load(page) {
    if (page === pageUrl(location.href)) return Promise.resolve({ doc: document, base: page });
    // A browser does not let a page from file:// fetch other pages.
    if (location.protocol === "file:") return Promise.resolve(null);
    if (!pages.has(page)) {
      pages.set(
        page,
        fetch(page)
          .then((r) => {
            const type = r.headers.get("content-type") || "";
            return r.ok && type.includes("html") ? r.text().then((text) => [text, r.url || page]) : null;
          })
          .then((got) => {
            if (!got) return null;
            const doc = new DOMParser().parseFromString(got[0], "text/html");
            return { doc, base: got[1] };
          })
          .catch(() => null),
      );
    }
    return pages.get(page);
  }

  function emptyTarget(el) {
    return el && el.tagName === "SPAN" && !el.hasChildNodes();
  }

  // The element that the target `el` (the element with the id) stands for.
  function block(el) {
    if (emptyTarget(el)) {
      // At the start of its holder: the target is the holder (a label of a
      // section, a figure, a table). Else the target is the next element
      // (a label of a paragraph).
      let prev = el.previousElementSibling;
      while (emptyTarget(prev)) prev = prev.previousElementSibling;
      const parent = el.parentElement;
      if (!prev && parent && parent.matches(HOLDERS)) return parent;
      let next = el.nextElementSibling;
      while (emptyTarget(next)) next = next.nextElementSibling;
      return next;
    }
    // A target in the text (an inline target): the block that holds it.
    if (el.matches(INLINE) && el.parentElement) {
      return el.parentElement.closest("p, li, dt, dd, td, th, caption, figcaption, blockquote, div, section");
    }
    return el;
  }

  // The first section of the page `doc`: the title of the page and its text.
  function firstSection(doc) {
    const body =
      doc.querySelector("[itemprop=articleBody]") ||
      doc.querySelector("[role=main]") ||
      doc.querySelector("div.body") ||
      doc.body;
    return body ? body.querySelector("section, div.section") : null;
  }

  // A copy of `el` for the popup, with links relative to `base`.
  function copy(el, doc, base) {
    const c = el.cloneNode(true);
    // The page has the ids already; the copy keeps none.
    c.removeAttribute("id");
    c.querySelectorAll("[id]").forEach((n) => n.removeAttribute("id"));
    // No permalinks, no scripts, no buttons that the scripts of the page added.
    c.querySelectorAll("a.headerlink, script, button.copybtn").forEach((n) => n.remove());
    if (doc !== document) {
      // Relative to the target page, not to this one.
      c.querySelectorAll("a[href]").forEach((a) => {
        a.href = new URL(a.getAttribute("href"), base).href;
      });
      c.querySelectorAll("img[src]").forEach((img) => {
        img.src = new URL(img.getAttribute("src"), base).href;
        img.removeAttribute("srcset");
      });
    }
    return c;
  }

  function section(el, doc, base) {
    const out = document.createElement("div");
    const heading = Array.from(el.children).find((c) => /^H[1-6]$/.test(c.tagName));
    if (heading) out.append(copy(heading, doc, base));
    let blocks = 0;
    let more = false;
    const subs = [];
    for (const child of el.children) {
      if (child === heading || emptyTarget(child) || child.matches(NAVIGATION)) continue;
      if (child.matches("section, div.section")) {
        subs.push(child);
      } else if (subs.length || blocks >= MAX_BLOCKS) {
        more = true; // only the first blocks before the first sub-section
      } else {
        out.append(copy(child, doc, base));
        blocks++;
      }
    }
    if (!blocks && subs.length) {
      // A section of sections: the titles of its sub-sections.
      const list = document.createElement("ul");
      subs.slice(0, MAX_SUBSECTIONS).forEach((sub) => {
        const h = Array.from(sub.children).find((c) => /^H[1-6]$/.test(c.tagName));
        if (!h) return;
        const item = document.createElement("li");
        item.textContent = copy(h, doc, base).textContent.trim();
        list.append(item);
      });
      if (list.children.length) out.append(list);
      more = subs.length > MAX_SUBSECTIONS;
    } else if (subs.length) {
      more = true;
    }
    if (more) {
      const p = document.createElement("p");
      p.className = "zd-preview-more";
      p.textContent = "…";
      out.append(p);
    }
    return out.children.length ? out : null;
  }

  // A term with its definition (a glossary, or an object of a domain).
  function term(el, doc, base) {
    const list = document.createElement("dl");
    list.className = el.parentElement ? el.parentElement.className : "";
    list.append(copy(el, doc, base));
    let next = el.nextElementSibling;
    while (next && next.tagName === "DT") next = next.nextElementSibling;
    for (; next && next.tagName === "DD"; next = next.nextElementSibling) {
      list.append(copy(next, doc, base));
    }
    return list;
  }

  // A rubric and the element after it, which the rubric is often the title of.
  function rubric(el, doc, base) {
    const out = document.createElement("div");
    out.append(copy(el, doc, base));
    let next = el.nextElementSibling;
    while (emptyTarget(next)) next = next.nextElementSibling;
    if (next && !next.matches("section, div.section, p.rubric")) out.append(copy(next, doc, base));
    return out;
  }

  // The popup content for the target `id` of the page `doc`, or null. A link
  // to the element that holds `a` gets none: its target is in view.
  function preview(a, doc, id, base) {
    let el = id ? doc.getElementById(id) : firstSection(doc);
    if (el && id) el = block(el);
    if (!el || el.matches(PAGE)) return null;
    if (doc === document && el.contains(a)) return null;
    if (el.matches("table.need")) return copy(el, doc, base); // a need card
    let body;
    if (el.matches("section, div.section")) body = section(el, doc, base);
    else if (el.matches("dt")) body = term(el, doc, base);
    else if (el.matches("p.rubric")) body = rubric(el, doc, base);
    else body = copy(el, doc, base);
    if (!body) return null;
    const wrap = document.createElement("div");
    wrap.className = "zd-preview-body";
    wrap.append(body);
    return wrap;
  }

  function target(a) {
    const url = new URL(a.getAttribute("href"), location.href);
    if (url.origin !== location.origin) return null; // fetch cannot read it
    return { page: pageUrl(url.href), id: decodeURIComponent(url.hash.slice(1)) };
  }

  function ensurePopup() {
    if (popup) return popup;
    popup = document.createElement("div");
    popup.className = "zd-preview";
    popup.setAttribute("role", "tooltip");
    popup.hidden = true;
    popup.addEventListener("mouseenter", () => clearTimeout(hideTimer));
    popup.addEventListener("mouseleave", scheduleHide);
    // In the content area: the rules of the theme and of the need cards start there.
    (document.querySelector(".rst-content") || document.body).appendChild(popup);
    return popup;
  }

  function place(a) {
    const gap = 6;
    const margin = 16;
    const r = a.getBoundingClientRect();
    const below = window.innerHeight - r.bottom - gap - margin;
    const above = r.top - gap - margin;
    // A popup that is higher than the space on each side gets shorter (it
    // scrolls), so that it does not cover the link.
    popup.style.maxHeight = "";
    if (popup.getBoundingClientRect().height > Math.max(below, above)) {
      popup.style.maxHeight = `${Math.max(below, above, 80)}px`;
    }
    const p = popup.getBoundingClientRect();
    const top = p.height <= below || below >= above ? r.bottom + gap : r.top - gap - p.height;
    const left = Math.min(Math.max(margin, r.left), window.innerWidth - margin - p.width);
    popup.style.top = `${Math.max(margin, top)}px`;
    popup.style.left = `${Math.max(margin, left)}px`;
  }

  function show(a) {
    const t = target(a);
    if (!t) return;
    load(t.page).then((got) => {
      if (link !== a || !got) return; // the pointer has gone, or no fetch
      const content = preview(a, got.doc, t.id, got.base);
      if (!content) return;
      ensurePopup();
      popup.replaceChildren(content);
      popup.scrollTop = 0;
      popup.style.top = "0px";
      popup.style.left = "0px";
      popup.hidden = false;
      place(a);
    });
  }

  function hide() {
    clearTimeout(showTimer);
    link = null;
    if (popup) popup.hidden = true;
  }

  function scheduleHide() {
    clearTimeout(showTimer);
    clearTimeout(hideTimer);
    hideTimer = setTimeout(hide, HIDE_DELAY);
  }

  function enter(a) {
    clearTimeout(hideTimer);
    if (a === link) return;
    clearTimeout(showTimer);
    if (popup) popup.hidden = true;
    link = a;
    showTimer = setTimeout(() => show(a), SHOW_DELAY);
  }

  // A link that gets a popup, but not one in a popup: no preview of a preview.
  function previewLink(el) {
    const a = el instanceof Element ? el.closest(LINKS) : null;
    return a && !a.closest(NO_PREVIEW) ? a : null;
  }

  function init() {
    document.addEventListener("mouseover", (e) => {
      const a = previewLink(e.target);
      if (a) enter(a);
    });
    document.addEventListener("mouseout", (e) => {
      const a = previewLink(e.target);
      if (a && !a.contains(e.relatedTarget)) scheduleHide();
    });
    document.addEventListener("focusin", (e) => {
      const a = previewLink(e.target);
      if (a) enter(a);
    });
    document.addEventListener("focusout", (e) => {
      if (previewLink(e.target)) scheduleHide();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") hide();
    });
    // The popup is fixed; a scroll of the page moves the link away from it.
    document.addEventListener(
      "scroll",
      (e) => {
        if (popup && !popup.hidden && !popup.contains(e.target)) hide();
      },
      true,
    );
  }

  // Only with a pointer that can hover; a tap follows the link.
  if (window.matchMedia("(hover: hover)").matches) {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", init);
    } else {
      init();
    }
  }
})();
