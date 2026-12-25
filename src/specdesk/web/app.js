const $ = (id) => document.getElementById(id);
const TOKEN = "specdesk_token";
let sources = [];
let imageUrl = null;
let run = 0; // increases with each question, so a slow old reply cannot replace a new one

async function api(path, options = {}) {
  const token = sessionStorage.getItem(TOKEN);
  const headers = { ...options.headers, ...(token && { Authorization: `Bearer ${token}` }) };
  const response = await fetch(path, { ...options, headers });
  if (response.ok) return response;
  const body = await response.json().catch(() => null);
  if (response.status === 401 && token) logout();
  const fields = (body?.error?.fields ?? []).map((f) => `${f.field}: ${f.message}`).join(" ");
  throw new Error([body?.error?.message ?? "The server did not respond.", fields].join(" ").trim());
}

const postJson = (path, body) =>
  api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

function show() {
  const loggedIn = Boolean(sessionStorage.getItem(TOKEN));
  $("login-view").hidden = loggedIn;
  $("desk").hidden = !loggedIn;
  $("account").hidden = !loggedIn;
}

function logout() {
  sessionStorage.removeItem(TOKEN);
  location.reload();
}

$("logout").addEventListener("click", logout);

$("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const credentials = Object.fromEntries(new FormData(event.target));
  $("login-error").textContent = "";
  try {
    if (event.submitter?.value === "register") await postJson("/auth/register", credentials);
    const { access_token } = await (await postJson("/auth/login", credentials)).json();
    sessionStorage.setItem(TOKEN, access_token);
    show();
    $("question").focus();
  } catch (error) {
    $("login-error").textContent = error.message;
  }
});

// ---- questions

$("question").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("ask-form").requestSubmit($("ask").hidden ? $("search") : $("ask"));
  }
});

$("ask-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = $("question").value.trim();
  if (question.length < 3) return;
  const mine = ++run;
  setResults([], "");
  $("error").textContent = $("meta").textContent = "";
  $("answer").hidden = true;
  $("answer").classList.remove("warn");
  $("answer").replaceChildren();
  $("ask").disabled = $("search").disabled = true;
  $("meta").textContent = "Searching…";
  try {
    if (event.submitter?.value === "ask") await ask(question, mine);
    else await searchOnly(question, mine);
  } catch (error) {
    if (mine === run) {
      $("meta").textContent = "";
      $("error").textContent = error.message;
    }
  } finally {
    if (mine === run) $("ask").disabled = $("search").disabled = false;
  }
});

async function searchOnly(question, mine) {
  const hits = await (await api(`/search?${new URLSearchParams({ q: question, k: 8 })}`)).json();
  if (mine !== run) return;
  $("meta").textContent = "";
  setResults(hits, hits.length ? "Best matching pages" : "No matching pages");
  if (hits.length) openPage(0);
}

async function ask(question, mine) {
  const response = await postJson("/ask", { question });
  let opened = false;
  for await (const { event, data } of readEvents(response.body)) {
    if (mine !== run) return;
    if (event === "sources") {
      setResults(data, "Pages searched for this answer");
      $("meta").textContent = "Reading the pages…";
    } else if (event === "text") {
      $("answer").hidden = false;
      $("answer").append(data);
    } else if (event === "citation" && sources[data.source]) {
      addCitation(data);
      if (!opened) openPage(data.source);
      opened = true;
    } else if (event === "done") {
      finish(data);
      if (!opened && sources.length) openPage(0);
    } else if (event === "error") {
      throw new Error(data);
    }
  }
}

async function* readEvents(body) {
  // EventSource cannot send a login header or a POST body, so the stream is read by hand.
  const reader = body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += value.replaceAll("\r", "");
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop(); // the last block may be incomplete
    for (const block of blocks) {
      const lines = block.split("\n");
      const event = lines.find((l) => l.startsWith("event: "))?.slice(7);
      const data = lines.filter((l) => l.startsWith("data: ")).map((l) => l.slice(6)).join("\n");
      if (event) yield { event, data: JSON.parse(data) };
    }
  }
}

function addCitation({ source, quote }) {
  const { code, page } = sources[source];
  const label = `${code}, p. ${page}`;
  const last = $("answer").lastElementChild;
  if (last?.textContent === label && last === $("answer").lastChild) return; // same page twice
  const button = document.createElement("button");
  button.type = "button";
  button.className = "cite";
  button.textContent = label;
  button.title = quote;
  button.addEventListener("click", () => openPage(source, quote));
  $("answer").append(button);
}

const WARNINGS = {
  uncited: "This answer cites no page, so do not rely on it.",
  cut_off: "This answer was cut off before it finished.",
  refused: "The model declined to answer this question.",
};

function finish({ status, model, cost_usd, seconds }) {
  $("answer").classList.toggle("warn", status !== "answered");
  $("error").textContent = WARNINGS[status] ?? "";
  const cost = cost_usd == null ? "" : `, $${cost_usd.toFixed(4)}`;
  $("meta").textContent = `${seconds} s${cost}, ${model}. Check values against the page: scans can be misread.`;
}

// ---- results and page image

function setResults(hits, title) {
  sources = hits;
  $("results-title").hidden = !title;
  $("results-title").textContent = title;
  $("results").replaceChildren(
    ...hits.map((hit, index) => {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      const where = document.createElement("span");
      where.className = "where";
      where.textContent = `${hit.code}, page ${hit.page}`;
      const passage = document.createElement("span");
      passage.className = "passage";
      passage.textContent = preview(hit.text);
      button.append(where, passage);
      button.addEventListener("click", () => openPage(index));
      item.append(button);
      return item;
    }),
  );
}

function preview(text) {
  const line = text.replace(/\s+/g, " ").trim();
  return line.length > 220 ? `${line.slice(0, 220)}…` : line;
}

async function openPage(index, quote) {
  const hit = sources[index];
  [...$("results").querySelectorAll("button")].forEach((button, i) => {
    button.setAttribute("aria-current", String(i === index));
    const passage = button.querySelector(".passage");
    passage.textContent = i === index && quote ? "" : preview(sources[i].text);
    if (i === index && quote) {
      const mark = document.createElement("mark");
      mark.textContent = preview(quote);
      passage.append(mark);
    }
  });
  $("page-title").textContent = `Loading ${hit.code}, page ${hit.page}…`;
  try {
    const response = await api(`/documents/${hit.document_id}/pages/${hit.page}/image`);
    const url = URL.createObjectURL(await response.blob());
    if (sources[index] !== hit) return URL.revokeObjectURL(url);
    if (imageUrl) URL.revokeObjectURL(imageUrl);
    imageUrl = url;
    $("page-image").src = url;
    $("page-image").alt = `Scan of ${hit.code}, page ${hit.page}`;
    $("page-image").hidden = false;
    $("page-title").textContent = `${hit.code}, page ${hit.page}: ${hit.title}`;
  } catch (error) {
    $("page-image").hidden = true;
    $("page-title").textContent = error.message;
  }
}

// ---- library

$("library-button").addEventListener("click", () => {
  $("library").showModal();
  loadDocuments();
});
$("library-close").addEventListener("click", () => $("library").close());

async function loadDocuments() {
  try {
    const documents = await (await api("/documents?limit=100")).json();
    $("documents").replaceChildren(
      ...documents.map((d) => {
        const item = document.createElement("li");
        item.textContent = `${d.code}: ${d.title} (${d.page_count} pages)`;
        return item;
      }),
    );
  } catch (error) {
    $("documents").textContent = error.message;
  }
}

$("upload-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  const button = form.querySelector("button");
  const status = $("upload-status");
  button.disabled = true;
  status.textContent = "Uploading…";
  try {
    let job = await (await api("/documents/upload", { method: "POST", body: new FormData(form) })).json();
    while (job.status === "queued" || job.status === "running") {
      status.textContent = job.status === "queued" ? "Waiting for the worker…" : `Reading, ${job.progress} pages done…`;
      await new Promise((resolve) => setTimeout(resolve, 1500));
      job = await (await api(`/jobs/${job.id}`)).json();
    }
    if (job.status === "failed") throw new Error(job.error);
    status.textContent = "Added. You can search it now.";
    form.reset();
    loadDocuments();
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

// ---- start

show();
try {
  const { enabled } = await (await api("/ask/status")).json();
  $("ask").hidden = !enabled;
  $("notice").hidden = enabled;
  if (!enabled) {
    $("search").textContent = "Find pages";
    $("search").classList.remove("quiet");
  }
} catch (error) {
  $("error").textContent = error.message;
}
