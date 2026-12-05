"use strict";

const copy = document.documentElement.lang === "cs" ? {
  loading: "Načítám chyby…", unavailable: "Chyby se z GitHubu nepodařilo načíst.",
  empty: "V tomto stavu nejsou žádné veřejné chyby.", noMatch: "V načtených chybách není žádná shoda.",
  open: "Otevřená", closed: "Uzavřená", sending: "Odesílám…",
  success: "Hlášení dorazilo týmu LuxOS. Číslo hlášení: ",
  invalid: "Doplňte název a popis alespoň o 10 znacích.",
  failed: "Doručení se nepodařilo potvrdit. Text zůstal ve formuláři.",
  rate: "Bylo odesláno příliš mnoho hlášení. Zkuste to později.",
  contact: "Zkontrolujte adresu pro odpověď.",
} : {
  loading: "Loading issues…", unavailable: "Issues could not be loaded from GitHub.",
  empty: "There are no public issues with this status.", noMatch: "No matches in the loaded issues.",
  open: "Open", closed: "Closed", sending: "Sending…",
  success: "The LuxOS team received your report. Report ID: ",
  invalid: "Enter a summary and a description of at least 10 characters.",
  failed: "Delivery could not be confirmed. Your report is still in the form.",
  rate: "Too many reports were sent. Try again later.",
  contact: "Check your reply email address.",
};

const list = document.querySelector("#issues");
const listStatus = document.querySelector("#issue-status");
const search = document.querySelector("#issue-search");
const filters = [...document.querySelectorAll("[data-issue-state]")];
const more = document.querySelector("#issue-more");
const retry = document.querySelector("#issue-retry");
const issuesUrl = "https://github.com/luxopes/LuxOS-Arch/issues";
const issuesApi = "https://api.github.com/repos/luxopes/LuxOS-Arch/issues";
let issues = [];
let state = "open";
let page = 1;
let hasMore = true;
let loadError = false;
let request;

function issueRow(issue) {
  const row = document.createElement("li");
  const link = document.createElement("a");
  link.href = `${issuesUrl}/${issue.number}`;
  link.textContent = issue.title;
  const meta = document.createElement("div");
  meta.className = "tracker-issue-meta";
  for (const text of [copy[issue.state], `#${issue.number}`, ...issue.labels]) {
    const item = document.createElement("span");
    item.textContent = text;
    meta.append(item);
  }
  row.append(link, meta);
  return row;
}

function renderIssues() {
  const query = search.value.trim().toLocaleLowerCase();
  const matches = issues.filter((issue) =>
    [issue.title, String(issue.number), `#${issue.number}`, ...issue.labels].some(
      (part) => part.toLocaleLowerCase().includes(query)));
  list.replaceChildren(...matches.map(issueRow));
  let message = "";
  if (loadError) message = copy.unavailable;
  else if (request) message = copy.loading;
  else if (!matches.length && query) message = copy.noMatch;
  else if (!issues.length && !hasMore) message = copy.empty;
  listStatus.textContent = message;
  listStatus.hidden = listStatus.textContent === "";
  more.hidden = !hasMore || loadError;
  more.disabled = Boolean(request);
  retry.hidden = !loadError;
  list.setAttribute("aria-busy", String(Boolean(request)));
}

async function loadIssues() {
  const pending = new AbortController();
  const timeout = setTimeout(() => pending.abort(), 12000);
  request = pending;
  loadError = false;
  renderIssues();
  try {
    const params = new URLSearchParams({ state, page, per_page: 40, sort: "updated" });
    const res = await fetch(`${issuesApi}?${params}`, { credentials: "omit", signal: pending.signal });
    if (!res.ok) throw new Error("issues");
    const rows = await res.json();
    if (request !== pending) return;
    if (!Array.isArray(rows)) throw new Error("issues");
    const known = new Set(issues.map((issue) => issue.number));
    for (const row of rows) {
      if (!row || row.pull_request || !Number.isSafeInteger(row.number) || row.number < 1 ||
          known.has(row.number) || typeof row.title !== "string" || !["open", "closed"].includes(row.state)) continue;
      const labels = Array.isArray(row.labels) ?
        row.labels.flatMap((label) => typeof label?.name === "string" ? [label.name] : []) : [];
      issues.push({ number: row.number, title: row.title, state: row.state, labels });
      known.add(row.number);
    }
    hasMore = Boolean(res.headers.get("link")?.includes('rel="next"'));
    page += 1;
  } catch {
    if (request === pending) loadError = true;
  } finally {
    clearTimeout(timeout);
    if (request === pending) {
      request = undefined;
      renderIssues();
    }
  }
}

for (const filter of filters) {
  filter.disabled = false;
  filter.addEventListener("click", () => {
    if (filter.dataset.issueState === state) return;
    request?.abort();
    state = filter.dataset.issueState;
    for (const button of filters) button.setAttribute("aria-pressed", String(button === filter));
    issues = [];
    page = 1;
    hasMore = true;
    void loadIssues();
  });
}

search.disabled = false;
search.addEventListener("input", renderIssues);
more.addEventListener("click", loadIssues);
retry.addEventListener("click", loadIssues);
void loadIssues();

const form = document.querySelector("#bug-report");
const fields = document.querySelector("#report-fields");
const submit = document.querySelector("#report-submit");
const reportStatus = document.querySelector("#report-status");

function showReportStatus(message, error = false) {
  reportStatus.hidden = false;
  reportStatus.textContent = message;
  reportStatus.toggleAttribute("data-error", error);
  reportStatus.focus();
}

fields.disabled = false;
submit.disabled = false;
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (submit.disabled) return;
  const data = Object.fromEntries([...new FormData(form)].map(([key, value]) => [key, value.trim()]));
  if (!data.title || [...data.details].length < 10) {
    showReportStatus(copy.invalid, true);
    return;
  }
  const lines = [data.title, data.component && `Component: ${data.component}`,
    data.version && `LuxOS: ${data.version}`].filter(Boolean);
  const payload = { kind: "bug", app: "luxos-web", message: lines.join("\n") + "\n\n" + data.details };
  if (data.version) payload.version = data.version;
  if (data.contact) payload.contact = data.contact;

  submit.disabled = true;
  fields.disabled = true;
  showReportStatus(copy.sending);
  try {
    const res = await fetch(form.action, {
      method: "POST", credentials: "omit", redirect: "error", signal: AbortSignal.timeout(20000),
      headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    const result = await res.json();
    if (!res.ok || result?.ok !== true || typeof result.id !== "string" || !result.id) {
      const message = res.status === 429 ? copy.rate : result?.error === "invalid_contact" ? copy.contact : copy.failed;
      showReportStatus(message, true);
      return;
    }
    form.reset();
    showReportStatus(copy.success + result.id);
  } catch {
    showReportStatus(copy.failed, true);
  } finally {
    fields.disabled = false;
    submit.disabled = false;
  }
});
