"use strict";

(() => {
  const API = "/api";
  const TOKEN_KEY = "pdfsummarizer.token";
  const SAVE_DELAY_MS = 700;

  const $ = (selector) => document.querySelector(selector);
  const els = {
    authView: $("#auth-view"), appView: $("#app-view"), userbar: $("#userbar"), userEmail: $("#user-email"),
    logout: $("#logout"), authForm: $("#auth-form"), email: $("#email"), password: $("#password"),
    passwordHint: $("#password-hint"), authError: $("#auth-error"), authSubmit: $("#auth-submit"),
    modeLogin: $("#mode-login"), modeSignup: $("#mode-signup"),
    docSearch: $("#doc-search"), chips: document.querySelectorAll(".library .chip"), docList: $("#doc-list"), docEmpty: $("#doc-empty"),
    banner: $("#mode-banner"), dropzone: $("#dropzone"), fileInput: $("#file-input"), maxMb: $("#max-mb"),
    processing: $("#processing"), processingText: $("#processing-text"),
    result: $("#result"), resultTitle: $("#result-title"), resultMeta: $("#result-meta"),
    copy: $("#copy"), download: $("#download"), remove: $("#delete"),
    tabs: document.querySelectorAll(".tab"), noteTools: $("#note-tools"), noteFilter: $("#note-filter"),
    noteChips: document.querySelectorAll("[data-notes]"), noteProgress: $("#note-progress"),
    noteProgressText: $("#note-progress-text"), noteStatus: $("#note-status"),
    panel: $("#panel"), placeholder: $("#placeholder"), toast: $("#toast"),
    chat: $("#chat"), chatLog: $("#chat-log"), chatSuggest: $("#chat-suggest"), chatForm: $("#chat-form"),
    chatInput: $("#chat-input"), chatSend: $("#chat-send"), chatClear: $("#chat-clear"),
  };

  const wide = window.matchMedia("(min-width: 1400px)");

  const state = {
    token: sessionStorage.getItem(TOKEN_KEY),
    docs: [],
    activeId: null,
    tab: "summary",
    query: "",
    engine: "all",
    noteQuery: "",
    noteView: "all", // all | starred | todo
    mode: "login",
    config: { max_upload_mb: 15, ai_enabled: false },
    chats: {}, // docId -> messages
    chatBusy: new Set(), // docIds waiting for an answer
    cards: {}, // docId -> { cards, index, flipped, known:Set, loading, engine }
    saveTimers: {},
    saveState: "",
  };

  /* ---------- Small helpers ---------- */

  function h(tag, props = {}, ...children) {
    const el = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (value === false || value == null) continue;
      if (key === "class") el.className = value;
      else if (key === "text") el.textContent = value;
      else if (key.startsWith("on")) el.addEventListener(key.slice(2).toLowerCase(), value);
      else el.setAttribute(key, value === true ? "" : value);
    }
    for (const child of children.flat()) {
      if (child == null || child === false) continue;
      el.append(child.nodeType ? child : document.createTextNode(child));
    }
    return el;
  }

  function highlight(text, query) {
    const q = query.trim().toLowerCase();
    if (!q) return document.createTextNode(text);
    const fragment = document.createDocumentFragment();
    const lower = text.toLowerCase();
    let from = 0;
    for (let at = lower.indexOf(q, from); at !== -1; at = lower.indexOf(q, from)) {
      if (at > from) fragment.append(text.slice(from, at));
      fragment.append(h("mark", { text: text.slice(at, at + q.length) }));
      from = at + q.length;
    }
    if (from < text.length) fragment.append(text.slice(from));
    return fragment;
  }

  let toastTimer;
  function toast(message, kind = "ok") {
    els.toast.textContent = message;
    els.toast.className = `toast is-${kind}`;
    els.toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { els.toast.hidden = true; }, 4200);
  }

  function formatDate(iso) {
    const date = new Date(iso);
    return Number.isNaN(date.getTime()) ? "" : date.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  }

  const isAI = (doc) => doc.engine !== "extractive";
  const activeDoc = () => state.docs.find((d) => d.id === state.activeId) || null;
  const effectiveTab = () => (state.tab === "chat" && wide.matches ? "summary" : state.tab);

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const area = h("textarea", { "aria-hidden": "true" });
      area.value = text;
      document.body.append(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }
  }

  /** Replace `target` with a text box. Enter saves, Escape cancels, leaving the box saves. */
  function editInline(target, initial, onCommit, { multiline = true, maxLength = 800 } = {}) {
    const box = h("textarea", { class: "inline-edit", rows: "1", maxlength: String(maxLength), "aria-label": "Edit text" });
    box.value = initial;
    let finished = false;
    const fit = () => { box.style.height = "auto"; box.style.height = `${box.scrollHeight}px`; };
    const finish = (save) => {
      if (finished) return;
      finished = true;
      onCommit(save ? box.value.trim() : null);
    };
    box.addEventListener("input", fit);
    box.addEventListener("blur", () => finish(true));
    box.addEventListener("keydown", (event) => {
      if (event.key === "Escape") { event.preventDefault(); finish(false); }
      else if (event.key === "Enter" && (!multiline || !event.shiftKey)) { event.preventDefault(); finish(true); }
    });
    target.replaceChildren(box);
    box.focus();
    box.setSelectionRange(box.value.length, box.value.length);
    fit();
  }

  /* ---------- API ---------- */

  function errorMessage(data, status) {
    const detail = data && data.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map((e) => e.msg).join(" ");
    if (status === 429) return "Too many requests. Wait a minute and try again.";
    if (status === 413) return "That file is too large.";
    return "Something went wrong. Try again.";
  }

  async function api(path, { method = "GET", body, form } = {}) {
    const options = { method, headers: {} };
    if (state.token) options.headers.Authorization = `Bearer ${state.token}`;
    if (form) {
      options.body = form;
    } else if (body) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    const response = await fetch(API + path, options);
    if (response.status === 204) return null;
    let data = null;
    try { data = await response.json(); } catch { /* non-JSON error body */ }
    if (!response.ok) {
      if (response.status === 401 && state.token && !path.startsWith("/auth/login")) logout();
      throw new Error(errorMessage(data, response.status));
    }
    return data;
  }

  /* ---------- Auth ---------- */

  function setMode(mode) {
    state.mode = mode;
    const signup = mode === "signup";
    els.modeLogin.setAttribute("aria-pressed", String(!signup));
    els.modeSignup.setAttribute("aria-pressed", String(signup));
    els.authSubmit.textContent = signup ? "Create account" : "Log in";
    els.password.autocomplete = signup ? "new-password" : "current-password";
    els.passwordHint.hidden = !signup;
    els.authError.hidden = true;
  }

  async function submitAuth(event) {
    event.preventDefault();
    els.authError.hidden = true;
    const email = els.email.value.trim();
    const password = els.password.value;
    if (!email || !password) {
      showAuthError("Enter your email and password.");
      return;
    }
    els.authSubmit.disabled = true;
    try {
      if (state.mode === "signup") await api("/auth/signup", { method: "POST", body: { email, password } });
      const token = await api("/auth/login", { method: "POST", form: new URLSearchParams({ username: email, password }) });
      state.token = token.access_token;
      sessionStorage.setItem(TOKEN_KEY, state.token);
      els.password.value = "";
      await enterApp();
    } catch (error) {
      showAuthError(error.message);
    } finally {
      els.authSubmit.disabled = false;
    }
  }

  function showAuthError(message) {
    els.authError.textContent = message;
    els.authError.hidden = false;
  }

  async function enterApp() {
    const [user, docs] = await Promise.all([api("/auth/me"), api("/documents")]);
    state.docs = docs;
    state.activeId = docs.length ? docs[0].id : null;
    els.userEmail.textContent = user.email;
    els.userbar.hidden = false;
    els.authView.hidden = true;
    els.appView.hidden = false;
    renderAll();
  }

  function logout() {
    Object.values(state.saveTimers).forEach(clearTimeout);
    state.token = null;
    state.docs = [];
    state.activeId = null;
    state.chats = {};
    state.cards = {};
    state.saveTimers = {};
    state.chatBusy.clear();
    sessionStorage.removeItem(TOKEN_KEY);
    els.userbar.hidden = true;
    els.appView.hidden = true;
    els.authView.hidden = false;
  }

  /* ---------- Library ---------- */

  function filteredDocs() {
    const q = state.query.trim().toLowerCase();
    return state.docs.filter((doc) => {
      if (state.engine === "ai" && !isAI(doc)) return false;
      if (state.engine === "extractive" && isAI(doc)) return false;
      if (!q) return true;
      return (
        doc.filename.toLowerCase().includes(q) ||
        doc.summary.toLowerCase().includes(q) ||
        doc.key_terms.some((term) => term.toLowerCase().includes(q))
      );
    });
  }

  function selectDoc(id) {
    state.activeId = id;
    state.tab = "summary";
    state.noteQuery = "";
    state.noteView = "all";
    els.noteFilter.value = "";
    renderAll();
  }

  function renderHistory() {
    const docs = filteredDocs();
    els.docList.replaceChildren(
      ...docs.map((doc) =>
        h("li", {},
          h("button", {
            class: "doc-item", type: "button",
            "aria-current": String(doc.id === state.activeId),
            onClick: () => selectDoc(doc.id),
          },
            h("span", { class: "doc-name", text: doc.filename }),
            h("span", { class: "doc-sub" },
              h("span", { text: `${doc.page_count} ${doc.page_count === 1 ? "page" : "pages"}` }),
              h("span", { text: formatDate(doc.created_at) }),
            ),
          ),
        ),
      ),
    );
    let message = "";
    if (!state.docs.length) message = "No documents yet. Upload your first PDF.";
    else if (!docs.length) message = "No documents match your search.";
    els.docEmpty.textContent = message;
    els.docEmpty.hidden = !message;
  }

  /* ---------- Notes (interactive) ---------- */

  const pointCount = (doc) => doc.notes.reduce((n, s) => n + s.points.length, 0);
  const doneCount = (doc) => doc.notes.reduce((n, s) => n + s.points.filter((p) => p.done).length, 0);

  function notesToMarkdown(doc) {
    return doc.notes
      .map((s) => `## ${s.heading}\n${s.points.map((p) => `- [${p.done ? "x" : " "}] ${p.starred ? "★ " : ""}${p.text}`).join("\n")}`)
      .join("\n\n");
  }

  function setSaveState(value) {
    state.saveState = value;
    els.noteStatus.textContent = value;
  }

  function scheduleSave(doc) {
    setSaveState("Saving…");
    clearTimeout(state.saveTimers[doc.id]);
    state.saveTimers[doc.id] = setTimeout(() => saveNotes(doc), SAVE_DELAY_MS);
  }

  async function saveNotes(doc) {
    const notes = doc.notes
      .map((s) => ({
        heading: (s.heading || "Untitled").trim().slice(0, 200) || "Untitled",
        points: s.points
          .map((p) => ({ text: p.text.trim().slice(0, 800), done: Boolean(p.done), starred: Boolean(p.starred) }))
          .filter((p) => p.text)
          .slice(0, 60),
      }))
      .slice(0, 40);
    try {
      await api(`/documents/${doc.id}/notes`, { method: "PUT", body: { notes } });
      if (doc.id === state.activeId) setSaveState("Saved");
    } catch (error) {
      setSaveState("Not saved");
      toast(error.message, "error");
    }
  }

  function changeNotes(doc, mutate, { rerender = true } = {}) {
    mutate();
    scheduleSave(doc);
    if (rerender) renderNotes(doc);
    updateNoteTools(doc);
  }

  function updateNoteTools(doc) {
    const total = pointCount(doc);
    const done = doneCount(doc);
    els.noteProgress.max = Math.max(total, 1);
    els.noteProgress.value = done;
    els.noteProgressText.textContent = total ? `${done} of ${total} reviewed` : "";
    els.noteChips.forEach((chip) => chip.setAttribute("aria-pressed", String(chip.dataset.notes === state.noteView)));
  }

  function renderNotes(doc) {
    const q = state.noteQuery.trim().toLowerCase();
    const view = state.noteView;
    const filtering = Boolean(q) || view !== "all";

    const blocks = [];
    doc.notes.forEach((section, si) => {
      const headingHit = q && section.heading.toLowerCase().includes(q);
      const visible = section.points
        .map((point, pi) => ({ point, pi }))
        .filter(({ point }) => {
          if (view === "starred" && !point.starred) return false;
          if (view === "todo" && point.done) return false;
          return !q || headingHit || point.text.toLowerCase().includes(q);
        });
      if (filtering && !visible.length) return;
      blocks.push(renderSection(doc, section, si, visible, filtering));
    });

    const children = [];
    if (!doc.notes.length) {
      children.push(h("p", { class: "empty", text: "No notes yet. Add a section to write your own, or ask the chat to explain a topic." }));
    } else if (!blocks.length) {
      children.push(h("p", { class: "empty", text: "Nothing matches. Clear the filter to see all notes." }));
    } else {
      children.push(...blocks);
    }
    children.push(
      h("button", {
        class: "btn btn-quiet btn-small add-section", type: "button", text: "+ Add section",
        onClick: () => addSection(doc),
      }),
    );
    els.panel.replaceChildren(...children);
  }

  function renderSection(doc, section, si, visible, filtering) {
    const title = h("h3", { class: "note-title", tabindex: "0", title: "Click to rename" }, highlight(section.heading, state.noteQuery));
    const rename = () =>
      editInline(title, section.heading, (value) => {
        if (value) changeNotes(doc, () => { section.heading = value; });
        else renderNotes(doc);
      }, { multiline: false, maxLength: 200 });
    title.addEventListener("click", rename);
    title.addEventListener("keydown", (event) => { if (event.key === "Enter") rename(); });

    const list = h("ul", { class: "points" }, ...visible.map(({ point, pi }) => renderPoint(doc, section, point, pi)));

    return h("section", { class: "note" },
      h("div", { class: "note-head" },
        title,
        h("button", {
          class: "icon-btn", type: "button", "aria-label": `Delete section ${section.heading}`, title: "Delete section", text: "✕",
          onClick: () => {
            if (section.points.length && !window.confirm(`Delete "${section.heading}" and its ${section.points.length} points?`)) return;
            changeNotes(doc, () => { doc.notes.splice(si, 1); });
          },
        }),
      ),
      list,
      filtering ? null : h("button", {
        class: "link-btn", type: "button", text: "+ Add point",
        onClick: () => addPoint(doc, section, list),
      }),
    );
  }

  function renderPoint(doc, section, point, pi) {
    const text = h("span", { class: "pt-text" }, highlight(point.text, state.noteQuery));
    const row = h("li", { class: `pt${point.done ? " is-done" : ""}${point.starred ? " is-starred" : ""}` });
    const startEdit = () =>
      editInline(text, point.text, (value) => {
        if (value === null) { renderNotes(doc); return; }
        if (!value) changeNotes(doc, () => { section.points.splice(pi, 1); });
        else changeNotes(doc, () => { point.text = value; });
      });

    row.append(
      h("input", {
        class: "pt-check", type: "checkbox", "aria-label": "Mark as reviewed", checked: point.done,
        onChange: (event) => changeNotes(doc, () => { point.done = event.target.checked; }),
      }),
      text,
      h("span", { class: "pt-actions" },
        h("button", {
          class: "icon-btn star", type: "button", "aria-pressed": String(point.starred),
          "aria-label": point.starred ? "Remove star" : "Star this point", title: "Star", text: point.starred ? "★" : "☆",
          onClick: () => changeNotes(doc, () => { point.starred = !point.starred; }),
        }),
        h("button", {
          class: "icon-btn", type: "button", title: "Ask the chat to explain this", "aria-label": "Ask the chat to explain this point", text: "Ask",
          onClick: () => askChat(`Explain this in simple words: "${point.text}"`),
        }),
        h("button", { class: "icon-btn", type: "button", title: "Edit", "aria-label": "Edit this point", text: "Edit", onClick: startEdit }),
        h("button", {
          class: "icon-btn", type: "button", title: "Delete", "aria-label": "Delete this point", text: "✕",
          onClick: () => changeNotes(doc, () => { section.points.splice(pi, 1); }),
        }),
      ),
    );
    return row;
  }

  function addPoint(doc, section, list) {
    const text = h("span", { class: "pt-text" });
    const row = h("li", { class: "pt" }, text);
    list.append(row);
    editInline(text, "", (value) => {
      if (value) changeNotes(doc, () => { section.points.push({ text: value, done: false, starred: false }); });
      else renderNotes(doc);
    });
  }

  function addSection(doc) {
    changeNotes(doc, () => { doc.notes.push({ heading: "New section", points: [] }); });
    const titles = els.panel.querySelectorAll(".note-title");
    const last = titles[titles.length - 1];
    if (last) last.click();
  }

  /* ---------- Flashcards ---------- */

  function deckFor(doc) {
    return state.cards[doc.id];
  }

  async function loadCards(doc, { force = false } = {}) {
    const existing = deckFor(doc);
    if (existing && (existing.loading || (!force && existing.cards))) return;
    state.cards[doc.id] = { cards: null, index: 0, flipped: false, known: new Set(), loading: true, engine: "" };
    renderResult();
    try {
      const data = await api(`/documents/${doc.id}/flashcards`, { method: "POST" });
      state.cards[doc.id] = { cards: data.cards, index: 0, flipped: false, known: new Set(), loading: false, engine: data.engine };
    } catch (error) {
      delete state.cards[doc.id];
      toast(error.message, "error");
    }
    renderResult();
  }

  function renderCards(doc) {
    const deck = deckFor(doc);
    if (!deck || deck.loading) {
      els.panel.replaceChildren(h("div", { class: "processing" }, h("span", { class: "spinner", "aria-hidden": "true" }), h("span", { text: "Writing flashcards…" })));
      if (!deck) loadCards(doc);
      return;
    }
    if (!deck.cards.length) {
      els.panel.replaceChildren(
        h("p", { class: "empty", text: "Not enough material to make flashcards from this document." }),
        h("button", { class: "btn", type: "button", text: "Try again", onClick: () => loadCards(doc, { force: true }) }),
      );
      return;
    }

    const card = deck.cards[deck.index];
    const faceText = deck.flipped ? card.answer : card.question;
    const flip = () => { deck.flipped = !deck.flipped; renderCards(doc); };
    const go = (step) => { deck.index = (deck.index + step + deck.cards.length) % deck.cards.length; deck.flipped = false; renderCards(doc); };
    const mark = (known) => {
      if (known) deck.known.add(deck.index); else deck.known.delete(deck.index);
      go(1);
    };

    const face = h("button", {
      class: `flashcard${deck.flipped ? " is-back" : ""}`, type: "button", id: "flashcard",
      "aria-label": `${deck.flipped ? "Answer" : "Question"}. Press to flip.`, onClick: flip,
    },
      h("span", { class: "fc-side", text: deck.flipped ? "Answer" : "Question" }),
      h("span", { class: "fc-text", text: faceText }),
      card.page ? h("span", { class: "fc-page", text: `Page ${card.page}` }) : null,
      h("span", { class: "fc-hint", text: deck.flipped ? "Click to see the question" : "Click to reveal the answer" }),
    );

    els.panel.replaceChildren(
      h("div", { class: "cards" },
        h("div", { class: "cards-top" },
          h("span", { class: "progress-text", text: `Card ${deck.index + 1} of ${deck.cards.length} · ${deck.known.size} known` }),
          h("span", { class: `tag${deck.engine !== "extractive" ? " tag-ai" : ""}`, text: deck.engine !== "extractive" ? "AI cards" : "Fill in the blank" }),
        ),
        face,
        h("div", { class: "card-controls" },
          h("button", { class: "btn", type: "button", text: "Previous", onClick: () => go(-1) }),
          h("button", { class: "btn", type: "button", text: "Review again", onClick: () => mark(false) }),
          h("button", { class: "btn btn-primary", type: "button", text: "Got it", onClick: () => mark(true) }),
          h("button", { class: "btn", type: "button", text: "Next", onClick: () => go(1) }),
        ),
        h("div", { class: "card-controls card-controls-quiet" },
          h("button", {
            class: "btn btn-quiet btn-small", type: "button", text: "Shuffle",
            onClick: () => {
              for (let i = deck.cards.length - 1; i > 0; i--) {
                const j = Math.floor(Math.random() * (i + 1));
                [deck.cards[i], deck.cards[j]] = [deck.cards[j], deck.cards[i]];
              }
              deck.index = 0; deck.flipped = false; deck.known.clear();
              renderCards(doc);
            },
          }),
          h("button", { class: "btn btn-quiet btn-small", type: "button", text: "New set", onClick: () => loadCards(doc, { force: true }) }),
        ),
        h("p", { class: "terms-help", text: "Keyboard: Space flips the card, the arrow keys move between cards." }),
      ),
    );
  }

  /* ---------- Other panels ---------- */

  function renderSummary(doc) {
    const paragraphs = doc.summary.split(/\n{2,}/).filter(Boolean);
    els.panel.replaceChildren(
      ...paragraphs.map((p) => h("p", { class: "reading", text: p })),
      h("button", {
        class: "btn btn-small summary-ask", type: "button", text: "Ask a question about this document",
        onClick: () => { state.tab = "chat"; renderResult(); els.chatInput.focus(); },
      }),
    );
  }

  function renderTerms(doc) {
    if (!doc.key_terms.length) {
      els.panel.replaceChildren(h("p", { class: "empty", text: "No key terms were found." }));
      return;
    }
    els.panel.replaceChildren(
      h("p", { class: "terms-help", text: "Select a term to ask the chat about it." }),
      h("div", { class: "terms" },
        ...doc.key_terms.map((term) =>
          h("button", { class: "term", type: "button", text: term, onClick: () => askChat(`What does the document say about ${term}?`) }),
        ),
      ),
    );
  }

  /* ---------- Chat ---------- */

  const CITE = /\((?:pp?\.)\s*(\d+)(?:\s*[–-]\s*\d+)?\)/g;

  function richText(text, message) {
    const pages = new Set((message.sources || []).map((s) => s.page));
    const withCites = (line) => {
      const nodes = [];
      let from = 0;
      for (const match of line.matchAll(CITE)) {
        if (match.index > from) nodes.push(line.slice(from, match.index));
        const page = Number(match[1]);
        nodes.push(
          pages.has(page)
            ? h("button", {
                class: "cite", type: "button", text: `p. ${page}`, title: `Show the passage from page ${page}`,
                onClick: (event) => {
                  const bubble = event.target.closest(".msg");
                  const target = bubble && bubble.querySelector(`details[data-page="${page}"]`);
                  if (target) { target.open = true; target.scrollIntoView({ block: "nearest", behavior: "smooth" }); }
                },
              })
            : h("span", { class: "cite is-plain", text: `p. ${page}` }),
        );
        from = match.index + match[0].length;
      }
      if (from < line.length) nodes.push(line.slice(from));
      return nodes;
    };

    const out = [];
    let bullets = null;
    for (const raw of text.split("\n")) {
      const line = raw.trimEnd();
      if (/^\s*[-*•]\s+/.test(line)) {
        if (!bullets) { bullets = h("ul"); out.push(bullets); }
        bullets.append(h("li", {}, withCites(line.replace(/^\s*[-*•]\s+/, ""))));
      } else {
        bullets = null;
        if (line.trim()) out.push(h("p", {}, withCites(line)));
      }
    }
    return out;
  }

  function renderMessage(message) {
    if (message.role === "user") {
      return h("div", { class: "msg msg-user" }, h("div", { class: "bubble", text: message.content }));
    }
    const sources = message.sources || [];
    return h("div", { class: "msg msg-bot" },
      h("div", { class: "bubble" }, ...richText(message.content, message)),
      sources.length
        ? h("div", { class: "sources" },
            h("span", { class: "sources-label", text: "From the document" }),
            ...sources.map((s) =>
              h("details", { "data-page": String(s.page) },
                h("summary", { text: `Page ${s.page}` }),
                h("p", { text: s.text }),
              ),
            ),
          )
        : null,
      h("div", { class: "msg-tools" },
        h("button", { class: "link-btn", type: "button", text: "Copy", onClick: async () => { await copyText(message.content); toast("Copied to clipboard."); } }),
        message.engine ? h("span", { class: "msg-engine", text: message.engine === "extractive" ? "Found in document" : "AI answer" }) : null,
      ),
    );
  }

  function renderChat() {
    const doc = activeDoc();
    if (!doc) return;
    const messages = state.chats[doc.id];
    const busy = state.chatBusy.has(doc.id);

    if (!messages) {
      els.chatLog.replaceChildren(h("div", { class: "processing" }, h("span", { class: "spinner", "aria-hidden": "true" }), h("span", { text: "Loading chat…" })));
      loadChat(doc.id);
      return;
    }

    const nodes = [];
    if (!messages.length) {
      nodes.push(
        h("div", { class: "msg msg-bot" },
          h("div", { class: "bubble" },
            h("p", { text: `Ask me anything about "${doc.filename}".` }),
            h("p", { text: state.config.ai_enabled
              ? "I answer from the document and show the pages. If it is not in the document, I say so and can still help from general knowledge."
              : "I find the answer in the document and show the page. Basic mode cannot answer beyond the document." }),
          ),
        ),
      );
    }
    nodes.push(...messages.map(renderMessage));
    if (busy) {
      nodes.push(h("div", { class: "msg msg-bot", "aria-label": "Thinking" },
        h("div", { class: "bubble typing" }, h("span"), h("span"), h("span"))));
    }
    els.chatLog.replaceChildren(...nodes);
    els.chatLog.scrollTop = els.chatLog.scrollHeight;

    // Suggested questions while the chat is still empty
    const suggestions = [];
    if (!messages.length) {
      suggestions.push("Summarize this document", "What are the key terms?");
      doc.key_terms.slice(0, 3).forEach((term) => suggestions.push(`What is ${term}?`));
    }
    els.chatSuggest.hidden = !suggestions.length;
    els.chatSuggest.replaceChildren(
      ...suggestions.map((q) => h("button", { class: "chip", type: "button", text: q, onClick: () => askChat(q) })),
    );
    els.chatSend.disabled = busy;
    els.chatClear.disabled = !messages.length;
  }

  async function loadChat(docId) {
    try {
      state.chats[docId] = await api(`/documents/${docId}/chat`);
    } catch (error) {
      state.chats[docId] = [];
      toast(error.message, "error");
    }
    if (docId === state.activeId) renderChat();
  }

  async function askChat(question) {
    const doc = activeDoc();
    const text = question.trim();
    if (!doc || !text) return;
    if (state.chatBusy.has(doc.id)) { toast("Wait for the current answer first."); return; }
    if (!state.chats[doc.id]) state.chats[doc.id] = [];

    if (!wide.matches) state.tab = "chat";
    const pending = { id: `tmp-${Date.now()}`, role: "user", content: text, sources: [] };
    state.chats[doc.id].push(pending);
    state.chatBusy.add(doc.id);
    renderResult();
    try {
      const turn = await api(`/documents/${doc.id}/chat`, { method: "POST", body: { message: text } });
      const list = state.chats[doc.id];
      const at = list.indexOf(pending);
      if (at !== -1) list.splice(at, 1, turn.user, turn.assistant);
      else list.push(turn.user, turn.assistant);
    } catch (error) {
      const list = state.chats[doc.id];
      const at = list.indexOf(pending);
      if (at !== -1) list.splice(at, 1);
      toast(error.message, "error");
      if (doc.id === state.activeId && !els.chatInput.value) els.chatInput.value = text;
    } finally {
      state.chatBusy.delete(doc.id);
      if (doc.id === state.activeId) renderResult();
    }
  }

  async function clearChat() {
    const doc = activeDoc();
    if (!doc || !(state.chats[doc.id] || []).length) return;
    if (!window.confirm("Clear this conversation?")) return;
    try {
      await api(`/documents/${doc.id}/chat`, { method: "DELETE" });
      state.chats[doc.id] = [];
      renderChat();
    } catch (error) {
      toast(error.message, "error");
    }
  }

  function fitChatInput() {
    els.chatInput.style.height = "auto";
    els.chatInput.style.height = `${Math.min(els.chatInput.scrollHeight, 140)}px`;
  }

  function submitChat(event) {
    event.preventDefault();
    const text = els.chatInput.value;
    if (!text.trim()) return;
    els.chatInput.value = "";
    fitChatInput();
    askChat(text);
  }

  /* ---------- Result ---------- */

  function textForTab(doc, tab) {
    if (tab === "notes") return notesToMarkdown(doc);
    if (tab === "terms") return doc.key_terms.join(", ");
    if (tab === "cards") {
      const deck = deckFor(doc);
      return deck && deck.cards ? deck.cards.map((c) => `Q: ${c.question}\nA: ${c.answer}`).join("\n\n") : "";
    }
    if (tab === "chat") {
      return (state.chats[doc.id] || []).map((m) => `${m.role === "user" ? "You" : "Assistant"}: ${m.content}`).join("\n\n");
    }
    return doc.summary;
  }

  const COPY_LABEL = { summary: "Copy summary", notes: "Copy notes", terms: "Copy terms", cards: "Copy cards", chat: "Copy chat" };

  function renderResult() {
    const doc = activeDoc();
    els.result.hidden = !doc;
    els.placeholder.hidden = Boolean(doc) || !els.processing.hidden;
    if (!doc) return;

    const tab = effectiveTab();
    els.result.dataset.tab = tab;
    els.resultTitle.textContent = doc.filename;
    els.resultMeta.replaceChildren(
      h("span", { class: "tag", text: `${doc.page_count} ${doc.page_count === 1 ? "page" : "pages"}` }),
      h("span", { class: "tag", text: `${doc.word_count.toLocaleString()} words` }),
      h("span", { class: `tag${isAI(doc) ? " tag-ai" : ""}`, text: isAI(doc) ? "AI summary" : "Basic summary" }),
      h("span", { class: "tag", text: formatDate(doc.created_at) }),
    );
    els.tabs.forEach((t) => t.setAttribute("aria-selected", String(t.dataset.tab === tab)));
    els.noteTools.hidden = tab !== "notes";
    els.copy.textContent = COPY_LABEL[tab];

    if (tab === "notes") {
      updateNoteTools(doc);
      els.noteStatus.textContent = state.saveState;
      renderNotes(doc);
    } else if (tab === "cards") {
      renderCards(doc);
    } else if (tab === "terms") {
      renderTerms(doc);
    } else if (tab === "summary") {
      renderSummary(doc);
    }
    renderChat();
  }

  function renderAll() {
    renderHistory();
    renderResult();
  }

  /* ---------- Actions ---------- */

  async function copyActive() {
    const doc = activeDoc();
    if (!doc) return;
    const text = textForTab(doc, effectiveTab());
    if (!text) { toast("Nothing to copy yet.", "error"); return; }
    await copyText(text);
    toast("Copied to clipboard.");
  }

  function downloadActive() {
    const doc = activeDoc();
    if (!doc) return;
    const chat = (state.chats[doc.id] || []).map((m) => (m.role === "user" ? `**You:** ${m.content}` : `**Assistant:** ${m.content}`)).join("\n\n");
    const markdown = [
      `# ${doc.filename}`,
      `## Summary\n\n${doc.summary}`,
      doc.notes.length ? `## Notes\n\n${notesToMarkdown(doc).replace(/^## /gm, "### ")}` : "",
      doc.key_terms.length ? `## Key terms\n\n${doc.key_terms.join(", ")}` : "",
      chat ? `## Questions and answers\n\n${chat}` : "",
    ].filter(Boolean).join("\n\n") + "\n";
    const url = URL.createObjectURL(new Blob([markdown], { type: "text/markdown" }));
    const link = h("a", { href: url, download: `${doc.filename.replace(/\.pdf$/i, "") || "document"}-notes.md` });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function deleteActive() {
    const doc = activeDoc();
    if (!doc || !window.confirm(`Delete "${doc.filename}", its notes and its chat?`)) return;
    try {
      clearTimeout(state.saveTimers[doc.id]);
      await api(`/documents/${doc.id}`, { method: "DELETE" });
      state.docs = state.docs.filter((d) => d.id !== doc.id);
      delete state.chats[doc.id];
      delete state.cards[doc.id];
      state.activeId = state.docs.length ? state.docs[0].id : null;
      renderAll();
      toast("Document deleted.");
    } catch (error) {
      toast(error.message, "error");
    }
  }

  function setBusy(busy, name = "") {
    els.processing.hidden = !busy;
    els.dropzone.classList.toggle("is-busy", busy);
    if (busy) els.processingText.textContent = `Reading ${name} and writing notes…`;
    renderResult();
  }

  async function handleFile(file) {
    if (!file) return;
    const maxMb = state.config.max_upload_mb;
    if (!(file.type === "application/pdf" || /\.pdf$/i.test(file.name))) {
      toast("Choose a PDF file.", "error");
      return;
    }
    if (file.size > maxMb * 1024 * 1024) {
      toast(`That file is over ${maxMb} MB.`, "error");
      return;
    }
    setBusy(true, file.name);
    try {
      const form = new FormData();
      form.append("file", file);
      const doc = await api("/documents/upload", { method: "POST", form });
      state.docs.unshift(doc);
      state.chats[doc.id] = [];
      state.activeId = doc.id;
      state.tab = "summary";
      state.noteQuery = "";
      state.noteView = "all";
      els.noteFilter.value = "";
      toast("Ready. Read the summary, or ask a question.");
    } catch (error) {
      toast(error.message, "error");
    } finally {
      els.fileInput.value = "";
      setBusy(false);
      renderAll();
    }
  }

  /* ---------- Wiring ---------- */

  function isTyping(target) {
    return target instanceof HTMLElement && (target.matches("input, textarea, select") || target.isContentEditable);
  }

  function bindEvents() {
    els.modeLogin.addEventListener("click", () => setMode("login"));
    els.modeSignup.addEventListener("click", () => setMode("signup"));
    els.authForm.addEventListener("submit", submitAuth);
    els.logout.addEventListener("click", logout);

    els.docSearch.addEventListener("input", () => { state.query = els.docSearch.value; renderHistory(); });
    els.chips.forEach((chip) =>
      chip.addEventListener("click", () => {
        state.engine = chip.dataset.engine;
        els.chips.forEach((c) => c.setAttribute("aria-pressed", String(c === chip)));
        renderHistory();
      }),
    );

    els.tabs.forEach((tab) =>
      tab.addEventListener("click", () => { state.tab = tab.dataset.tab; renderResult(); }),
    );
    els.noteFilter.addEventListener("input", () => {
      state.noteQuery = els.noteFilter.value;
      const doc = activeDoc();
      if (doc) renderNotes(doc);
    });
    els.noteChips.forEach((chip) =>
      chip.addEventListener("click", () => {
        state.noteView = chip.dataset.notes;
        const doc = activeDoc();
        if (doc) { updateNoteTools(doc); renderNotes(doc); }
      }),
    );

    els.copy.addEventListener("click", copyActive);
    els.download.addEventListener("click", downloadActive);
    els.remove.addEventListener("click", deleteActive);

    els.chatForm.addEventListener("submit", submitChat);
    els.chatClear.addEventListener("click", clearChat);
    els.chatInput.addEventListener("input", fitChatInput);
    els.chatInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        els.chatForm.requestSubmit();
      }
    });

    document.addEventListener("keydown", (event) => {
      if (effectiveTab() !== "cards" || isTyping(event.target) || event.ctrlKey || event.metaKey || event.altKey) return;
      const doc = activeDoc();
      const deck = doc && deckFor(doc);
      if (!deck || !deck.cards || !deck.cards.length) return;
      if (event.key === " " || event.key === "Enter") {
        if (event.target instanceof HTMLButtonElement && event.target.id !== "flashcard") return;
        event.preventDefault();
        deck.flipped = !deck.flipped;
        renderCards(doc);
        const face = $("#flashcard");
        if (face) face.focus();
      } else if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
        event.preventDefault();
        deck.index = (deck.index + (event.key === "ArrowRight" ? 1 : -1) + deck.cards.length) % deck.cards.length;
        deck.flipped = false;
        renderCards(doc);
      }
    });

    wide.addEventListener("change", () => { if (activeDoc()) renderResult(); });

    els.fileInput.addEventListener("change", () => handleFile(els.fileInput.files[0]));
    ["dragenter", "dragover"].forEach((type) =>
      els.dropzone.addEventListener(type, (event) => { event.preventDefault(); els.dropzone.classList.add("is-over"); }),
    );
    ["dragleave", "drop"].forEach((type) =>
      els.dropzone.addEventListener(type, (event) => { event.preventDefault(); els.dropzone.classList.remove("is-over"); }),
    );
    els.dropzone.addEventListener("drop", (event) => handleFile(event.dataTransfer.files[0]));
  }

  async function loadConfig() {
    try {
      const response = await fetch(`${API}/config`);
      if (response.ok) state.config = await response.json();
    } catch { /* keep defaults */ }
    els.maxMb.textContent = state.config.max_upload_mb;
    if (!state.config.ai_enabled) {
      els.banner.textContent = "Basic mode: summaries and chat answers are taken from your document. Add an AI key on the server for written answers and general questions.";
      els.banner.hidden = false;
    }
  }

  async function init() {
    bindEvents();
    setMode("login");
    await loadConfig();
    if (state.token) {
      try {
        await enterApp();
      } catch {
        logout();
      }
    }
  }

  init();
})();
