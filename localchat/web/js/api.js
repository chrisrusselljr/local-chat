/** Calls to the local server. Failures throw an Error with a readable message. */

async function call(method, path, body) {
  let response;
  try {
    response = await fetch("/api" + path, {
      method,
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body && JSON.stringify(body),
    });
  } catch {
    throw new Error("Local Chat’s server is not responding. Quit and reopen the app.");
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

export const api = {
  state: () => call("GET", "/state"),
  restartModel: () => call("POST", "/model/restart"),
  models: () => call("GET", "/models"),
  switchModel: (id) => call("PUT", "/model", { id }),
  showModelsFolder: () => call("POST", "/models/show-folder"),
  suggestedModels: () => call("GET", "/models/suggested"),
  modelSizes: (link) => call("POST", "/models/sizes", { link }),
  download: (link = "", label = "") => call("POST", "/download", { link, label }),
  cancelDownload: () => call("DELETE", "/download"),
  chats: (query) => call("GET", "/chats?q=" + encodeURIComponent(query)),
  shelf: () => call("GET", "/shelf"),
  eraseChat: (id) => call("DELETE", `/shelf/${id}`),
  createChat: (options) => call("POST", "/chats", options),
  chat: (id) => call("GET", `/chats/${id}`),
  readAhead: (id, typing = false, options = {}) => call("POST", `/chats/${id}/read-ahead`, { typing, ...options }),
  updateChat: (id, changes) => call("PATCH", `/chats/${id}`, changes),
  deleteChat: (id) => call("DELETE", `/chats/${id}`),
  restoreChat: (id) => call("POST", `/chats/${id}/restore`),
  send: (id, message) => call("POST", `/chats/${id}/messages`, message),
  sendFirst: (id, item) => call("POST", `/chats/${id}/queue/${item}/first`),
  unqueue: (id, item) => call("DELETE", `/chats/${id}/queue/${item}`),
  suggest: (id) => call("POST", `/chats/${id}/suggest`),
  retry: (id) => call("POST", `/chats/${id}/retry`),
  stop: (id) => call("POST", `/chats/${id}/stop`),
  decide: (id, call_id, allow) => call("POST", `/chats/${id}/decide`, { id: call_id, allow }),
  saveSearchKey: (key) => call("PUT", "/search-key", { key }),
  reword: (chat, text) => call("POST", "/reword", { chat, text }),
  shareWithAgents: (all) => call("PUT", "/agents", { all }),
  upload: (type, data) => call("POST", "/images", { type, data }),
};

/** Follow the reply in progress. Returns a function that stops listening. */
export function watch(chatId, onEvent, onLost) {
  const source = new EventSource(`/api/chats/${chatId}/events`);
  let ended = false;
  source.onmessage = ({ data }) => {
    const event = JSON.parse(data);
    if (event.type === "done") {
      ended = true;
      source.close();
    }
    onEvent(event);
  };
  source.onerror = () => {
    // A 204 (nothing in progress) and a dropped connection both land here.
    if (ended || source.readyState !== EventSource.CLOSED) return;
    onLost();
  };
  return () => source.close();
}
