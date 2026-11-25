const links = [...document.querySelectorAll(".arrow")];
const panels = [...document.querySelectorAll(".edge")];

function selectLink() {
  const selected = panels.find(panel => "#" + panel.id === location.hash) || panels[0];
  for (const panel of panels) panel.hidden = panel !== selected;
  for (const link of links) {
    link.setAttribute("aria-current", String(selected && link.hash === "#" + selected.id));
  }
}

window.addEventListener("hashchange", selectLink);
selectLink();


// Step 5b chat panel. The server answers from reviewed data only (src/symptoms/chat.py); no model here.
const chat = document.querySelector("#chat");
if (chat) {
  const log = chat.querySelector(".log"), choices = chat.querySelector(".choices"), form = chat.querySelector("form");
  const store = {
    get() { try { return JSON.parse(sessionStorage.getItem("chat") || "null"); } catch { return null; } },
    set(v) { try { sessionStorage.setItem("chat", JSON.stringify(v)); } catch {} },
  };
  const saved = store.get();
  let state = (saved && saved.state) || (chat.dataset.code ? {stage: "diagnosis", code: chat.dataset.code} : {stage: "start"});
  // Arriving on a diagnosis page by any route puts the chat on that diagnosis.
  if (chat.dataset.code && state.code !== chat.dataset.code) state = {stage: "diagnosis", code: chat.dataset.code};
  let history = (saved && saved.history) || [];

  function line(kind, text) {
    const p = document.createElement("p");
    p.className = "msg " + kind;
    p.textContent = text;
    log.append(p);
    log.scrollTop = log.scrollHeight;
  }
  function render(options) {
    choices.replaceChildren(...options.map(c => {
      const b = document.createElement("button");
      b.type = "button"; b.textContent = c.label;
      b.addEventListener("click", () => send({choice: c.value}, c.label));
      return b;
    }));
  }
  async function send(body, shown) {
    line("user", shown); history.push(["user", shown]);
    let reply;
    try {
      const res = await fetch("/chat", {method: "POST", headers: {"Content-Type": "application/json"},
                                        body: JSON.stringify(Object.assign({state}, body))});
      reply = await res.json();
      if (!res.ok) throw new Error(reply.error || "error");
    } catch (e) { line("bot", "Sorry, that did not work. Try again."); return; }
    if (reply.urgent) { line("urgent", reply.urgent); history.push(["urgent", reply.urgent]); }
    for (const m of reply.messages) { line("bot", m); history.push(["bot", m]); }
    state = reply.state;
    render(reply.choices);
    store.set({state, history: history.slice(-40), choices: reply.choices});
    if (reply.open && reply.open !== chat.dataset.code) {
      location.href = "/?" + new URLSearchParams({disease: reply.open, depth: chat.dataset.depth || "2"}) + "#chat";
    }
  }
  for (const b of chat.querySelectorAll(".suggestions button")) {
    b.addEventListener("click", () => send({choice: b.dataset.value}, b.textContent.trim()));
  }
  for (const [kind, text] of history) line(kind, text);
  render((saved && saved.choices) || []);
  form.addEventListener("submit", e => {
    e.preventDefault();
    const q = form.q.value.trim();
    if (!q) return;
    form.q.value = "";
    send({text: q}, q);
  });
  chat.querySelector(".clear").addEventListener("click", () => {
    history = []; state = chat.dataset.code ? {stage: "diagnosis", code: chat.dataset.code} : {stage: "start"};
    store.set(null); log.replaceChildren(); render([]);
  });
}
