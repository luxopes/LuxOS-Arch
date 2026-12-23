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
const issuesApi = "/api/public-issues";
const pageSize = 40;
let issues = [];
let state = "open";
let visibleCount = pageSize;
let loadError = false;
let loading = false;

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
  const inState = issues.filter((issue) => state === "all" || issue.state === state);
  const matches = inState.filter((issue) =>
    [issue.title, String(issue.number), `#${issue.number}`, ...issue.labels].some(
      (part) => part.toLocaleLowerCase().includes(query)));
  list.replaceChildren(...matches.slice(0, visibleCount).map(issueRow));
  let message = "";
  if (loadError) message = copy.unavailable;
  else if (loading) message = copy.loading;
  else if (!matches.length && query) message = copy.noMatch;
  else if (!inState.length) message = copy.empty;
  listStatus.textContent = message;
  listStatus.hidden = listStatus.textContent === "";
  more.hidden = matches.length <= visibleCount;
  retry.hidden = !loadError;
  list.setAttribute("aria-busy", String(loading));
}

async function loadIssues() {
  if (loading) return;
  loading = true;
  loadError = false;
  renderIssues();
  try {
    const res = await fetch(issuesApi, { credentials: "omit", signal: AbortSignal.timeout(12000) });
    if (!res.ok) throw new Error("issues");
    const { issues: rows } = await res.json();
    if (!Array.isArray(rows)) throw new Error("issues");
    issues = rows.filter((row) => row && Number.isSafeInteger(row.number) && row.number > 0 &&
      typeof row.title === "string" && ["open", "closed"].includes(row.state) &&
      Array.isArray(row.labels) && row.labels.every((label) => typeof label === "string"));
  } catch {
    loadError = true;
  } finally {
    loading = false;
    renderIssues();
  }
}

for (const filter of filters) {
  filter.disabled = false;
  filter.addEventListener("click", () => {
    if (filter.dataset.issueState === state) return;
    state = filter.dataset.issueState;
    for (const button of filters) button.setAttribute("aria-pressed", String(button === filter));
    visibleCount = pageSize;
    renderIssues();
  });
}

search.disabled = false;
search.addEventListener("input", () => {
  visibleCount = pageSize;
  renderIssues();
});
more.addEventListener("click", () => {
  visibleCount += pageSize;
  renderIssues();
});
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
