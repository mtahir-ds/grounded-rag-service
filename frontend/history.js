/* Chat history, kept only in this browser and separately for each user. */
(() => {
  "use strict";

  const MAX_CHATS = 20;
  const MAX_ITEMS = 30;
  const key = (user) => `rag-chats:${(user || "").toLowerCase()}`;

  function load(user) {
    try {
      const chats = JSON.parse(localStorage.getItem(key(user))) || [];
      // A question without a result was interrupted by a reload or logout.
      return chats.map((chat) => ({
        ...chat,
        items: chat.items.map((item) =>
          item.response || item.error ? item : { ...item, error: "Interrupted before an answer arrived." }),
      }));
    } catch {
      return [];
    }
  }

  function save(user, chats) {
    const trimmed = chats.slice(0, MAX_CHATS).map((c) => ({ ...c, items: c.items.slice(-MAX_ITEMS) }));
    try {
      localStorage.setItem(key(user), JSON.stringify(trimmed));
    } catch {
      /* Storage is full or disabled: the history simply stays in memory. */
    }
  }

  /* Remove answers built from documents that no longer exist. */
  function purge(chats, documentIds) {
    let changed = false;
    const next = chats.map((chat) => ({
      ...chat,
      items: chat.items.map((item) => {
        const stale = item.response?.retrieved_chunks.some((c) => !documentIds.has(c.document_id));
        if (!stale) return item;
        changed = true;
        return {
          id: item.id,
          question: item.question,
          error: "This answer was removed because it used a document that has been deleted.",
        };
      }),
    }));
    return changed ? next : chats;
  }

  window.chatHistory = { load, save, purge };
})();
