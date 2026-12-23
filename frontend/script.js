"use strict";

const element = (id) => document.getElementById(id);
const presets = {
  language_detector: { text: "Bonjour à tous. Ceci est une démonstration de la détection de langue." },
  sentiment_analysis: { text: "I loved the fast and friendly service." },
  word_counter: { text: "Warm workers run queued jobs. Workers return results." },
  text_reverser: { text: "Hello from SOPM" },
  csv_parser: { csv_data: "name,score\nAsha,72\nNoah,95\n" },
  prime_checker: { number: 97 },
};
const categoryLabels = {
  text_analysis: "Text analysis", data_processing: "Data processing", math_compute: "Math",
  api_integrations: "Integrations", utilities: "Utilities",
};

let token = "";
let mode;
let signedIn = false;
let canSignIn = false;
let cases = [];
let demoCase = null;
let demoJob = null;
let workspaceBusy = false;
let noticeTimer;
let generation = 0;
let selectedJob = null;
let catalog = new Map();
let refreshBusy = false;
let jobSnapshot = "";

function notice(text, error = false) {
  const target = element("notice");
  target.hidden = !text;
  target.textContent = text;
  target.dataset.state = error ? "error" : "";
  window.clearTimeout(noticeTimer);
  if (text && !error) noticeTimer = window.setTimeout(() => { target.hidden = true; }, 5000);
}

async function api(path, { method = "GET", body } = {}) {
  const current = generation;
  const headers = {};
  if (token) headers.Authorization = "Bearer " + token;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const url = path.startsWith("/auth/") ? path : "/api" + path;
  let response;
  try {
    response = await fetch(url, {
      method, headers, body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(9000),
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    const unavailable = new Error("Could not reach SOPM. Try again in a moment.");
    unavailable.status = 503;
    throw unavailable;
  }

  if (current !== generation) throw new DOMException("Connection changed", "AbortError");
  const data = response.headers.get("Content-Type")?.includes("application/json")
    ? await response.json() : null;
  if (!response.ok || data === null) {
    const error = new Error(data?.error || "SOPM is temporarily unavailable. Try again in a moment.");
    error.status = response.status;
    if (response.status === 401 && signedIn && !path.startsWith("/demo/")) {
      element("sign-in").hidden = !canSignIn;
      error.message = "Your session expired. Sign in to use your workspace again.";
    }
    throw error;
  }
  return data;
}

function run(action) {
  return async (event) => {
    event?.preventDefault();
    notice("");
    try {
      await action();
    } catch (error) {
      if (error.name !== "AbortError") notice(error.message, true);
    }
  };
}

function syncWorkflowButtons() {
  const available = Boolean((token || signedIn) && !workspaceBusy && element("workflows").value);
  element("workflow-run").disabled = !available;
  element("workflow-delete").disabled = !available;
}

function setConnected(connected) {
  const connection = element("connection");
  connection.textContent = connected ? "Connected" : (mode === "public" ? "Guest" : "Disconnected");
  connection.dataset.state = connected ? "connected" : "";
  for (const id of ["function", "run-button", "refresh", "workflows", "workflow-save"]) {
    element(id).disabled = !connected;
  }
  element("connect-button").hidden = connected;
  element("token").disabled = connected;
  element("connect-form").dataset.connected = String(connected);
  element("disconnect-button").hidden = !connected;
  element("sign-out").hidden = !signedIn;
  syncWorkflowButtons();
}

function resetConnection() {
  generation += 1;
  token = "";
  selectedJob = null;
  catalog = new Map();
  element("function").replaceChildren(new Option("Connect to load functions", ""));
  element("workflows").replaceChildren(new Option("Connect to load workflows", ""));
  for (const id of ["pending", "running", "completed", "failed", "average"]) {
    element(id).textContent = "—";
  }
  element("function-description").textContent = "Choose a function from the catalog.";
  element("payload").value = "{}";
  element("job-status").replaceChildren();
  element("result-caption").textContent = "Submit work or select a job to inspect its result.";
  element("result").textContent = "No job selected.";
  jobSnapshot = "";
  renderJobs([], "Connect to view recent jobs.");
  setConnected(false);
}

function updateFunction() {
  const name = element("function").value;
  element("function-description").textContent = catalog.get(name) || "Choose a function.";
  const livePreset = cases.find((item) => item.function_name === name)?.payload;
  const fallback = mode === "local" ? presets[name] : undefined;
  element("payload").value = JSON.stringify(livePreset || fallback || {}, null, 2);
}

function renderCatalog(data) {
  const select = element("function");
  select.replaceChildren();
  for (const [category, functions] of Object.entries(data.categories)) {
    if (!functions.length) continue;
    const group = document.createElement("optgroup");
    group.label = categoryLabels[category] || category;
    for (const item of functions) {
      catalog.set(item.name, item.description);
      group.append(new Option(item.name.replaceAll("_", " "), item.name));
    }
    select.append(group);
  }
  if (catalog.has("language_detector")) select.value = "language_detector";
  updateFunction();
}

function badge(status) {
  const label = document.createElement("span");
  label.className = "status";
  label.dataset.status = status;
  label.textContent = status === "pending" ? "queued" : status;
  return label;
}

function renderJobs(jobs, emptyMessage = "No jobs yet.") {
  const body = element("jobs");
  body.replaceChildren();
  if (!jobs.length) {
    const cell = body.insertRow().insertCell();
    cell.colSpan = 4;
    cell.textContent = emptyMessage;
    return;
  }
  for (const job of jobs) {
    const row = body.insertRow();
    const button = document.createElement("button");
    button.type = "button";
    button.className = "job-link";
    button.textContent = "#" + job.job_id;
    button.addEventListener("click", run(() => selectJob(job.job_id)));
    row.insertCell().append(button);
    row.insertCell().textContent = job.function_name.replaceAll("_", " ");
    row.insertCell().append(badge(job.status));
    row.insertCell().textContent = formatTime(job.execution_time_ms);
  }
}

function formatTime(ms) {
  return ms == null ? "—" : Number(ms).toLocaleString(undefined, { maximumFractionDigits: 1 }) + " ms";
}

async function selectJob(id) {
  selectedJob = id;
  const job = await api("/status/" + id);
  if (selectedJob !== id) return;
  element("job-status").replaceChildren(badge(job.status));
  element("result-caption").textContent = "#" + id + " · " + job.function_name + " · " + formatTime(job.execution_time_ms);
  element("result").textContent = job.result == null ? "Waiting for execution…" : JSON.stringify(job.result, null, 2);
  return job;
}

async function refresh() {
  if (!(token || signedIn) || refreshBusy) return;
  refreshBusy = true;
  try {
    const [stats, recent] = await Promise.all([api("/stats"), api("/jobs?limit=15")]);
    for (const [state, count] of Object.entries(stats.status_counts)) element(state).textContent = count;
    element("average").textContent = formatTime(stats.average_execution_time_ms);
    const snapshot = JSON.stringify(recent.jobs);
    if (snapshot !== jobSnapshot) {
      renderJobs(recent.jobs);
      jobSnapshot = snapshot;
    }
    const currentJob = recent.jobs.find((job) => job.job_id === selectedJob);
    const status = element("job-status").firstElementChild?.dataset.status;
    if (selectedJob !== null && (!status || status === "pending" || status === "running" || (currentJob && currentJob.status !== status))) {
      await selectJob(selectedJob);
    }
  } finally {
    refreshBusy = false;
  }
}

async function refreshWorkflows(preferredId = element("workflows").value) {
  const data = await api("/user-functions");
  const select = element("workflows");
  select.replaceChildren(new Option(data.functions.length ? "Choose a workflow" : "No saved workflows", ""));
  for (const workflow of data.functions) select.append(new Option(workflow.name, workflow.id));
  if (data.functions.some((workflow) => workflow.id === preferredId)) select.value = preferredId;
  syncWorkflowButtons();
}

function parseInput(id) {
  try {
    return JSON.parse(element(id).value);
  } catch {
    throw new Error("Enter valid JSON in " + (id === "payload" ? "Input JSON." : "Steps JSON."));
  }
}

async function queue(path, data) {
  if (workspaceBusy) return;
  workspaceBusy = true;
  element("run-button").disabled = true;
  syncWorkflowButtons();
  try {
    const job = await api(path, { method: "POST", body: data });
    selectedJob = job.job_id;
    element("job-status").replaceChildren(badge("pending"));
    element("result-caption").textContent = "#" + job.job_id + " · " + job.function_name;
    element("result").textContent = "Waiting for execution…";
    await selectJob(job.job_id);
    await refresh();
  } finally {
    workspaceBusy = false;
    element("run-button").disabled = !(token || signedIn);
    syncWorkflowButtons();
  }
}

function showCase(item) {
  if (demoCase !== item) {
    demoJob = null;
    element("demo-status").replaceChildren();
    element("demo-progress").textContent = "Run this example to see its result.";
    element("demo-summary").hidden = true;
    element("demo-json").hidden = true;
    element("demo-retry").hidden = true;
  }
  demoCase = item;
  const choices = element("demo-choices");
  for (const button of choices.children) {
    button.setAttribute("aria-pressed", String(button.dataset.case === item.id));
  }
  element("demo-description").textContent = item.detail;
  element("demo-input").textContent = item.payload.text || item.payload.csv_data;
  const source = element("demo-source");
  source.textContent = item.source.title;
  source.href = item.source.url;
  source.hidden = false;
  element("demo-run").disabled = false;
}

async function loadCases() {
  const data = await api("/demo/cases");
  cases = data.cases;
  const choices = element("demo-choices");
  choices.replaceChildren();
  for (const item of cases) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "secondary";
    button.dataset.case = item.id;
    button.textContent = item.title;
    button.addEventListener("click", () => showCase(item));
    choices.append(button);
  }
  if (cases.length) showCase(cases[0]);
}

function summaryOf(job) {
  if (!job.result) return "";
  if (job.status === "failed") return job.result.error || "The worker could not finish this job.";
  const output = job.result.result;
  if (job.function_name === "language_detector") {
    const names = Intl.DisplayNames && new Intl.DisplayNames(["en"], { type: "language", fallback: "code" });
    const name = names ? names.of(output.language) : output.language;
    return name + " · Model score " + Number(output.confidence).toFixed(2);
  }
  if (job.function_name === "sentiment_analysis") {
    return output.sentiment + " · Polarity " + Number(output.polarity).toFixed(2);
  }
  return output.row_count + " rows · " + output.column_count + " columns";
}

function showDemoJob(job) {
  element("demo-status").replaceChildren(badge(job.status));
  const complete = job.status === "completed" || job.status === "failed";
  const statusText = complete ? "Scheduler-to-worker time " + formatTime(job.execution_time_ms)
    : job.status === "running" ? "The worker is running this job." : "Waiting in the queue.";
  element("demo-progress").textContent = "Job #" + job.job_id + " · " + statusText;
  const summary = element("demo-summary");
  summary.hidden = !complete;
  summary.textContent = summaryOf(job);
  element("demo-json").hidden = !job.result;
  element("demo-output").textContent = job.result ? JSON.stringify(job.result, null, 2) : "";
  return complete;
}

async function pollDemo() {
  const deadline = Date.now() + 60000;
  while (Date.now() < deadline) {
    try {
      if (showDemoJob(await api("/demo/jobs/" + demoJob))) return;
    } catch (error) {
      if (error.status === 404) {
        demoJob = null;
        throw new Error("This demo job expired. Run another example.");
      }
      if (error.status < 500) throw error;
      element("demo-progress").textContent = "Reconnecting to the job…";
    }
    await new Promise((resolve) => window.setTimeout(resolve, 1250));
  }
  element("demo-progress").textContent = "The job is taking longer than expected. Check its status shortly.";
  element("demo-retry").hidden = false;
}

async function runDemo(submit) {
  if (element("demo-run").disabled) return;
  element("demo-run").disabled = true;
  element("demo-retry").hidden = true;
  for (const button of element("demo-choices").children) button.disabled = true;
  try {
    if (submit) {
      demoJob = null;
      element("demo-progress").textContent = "Submitting the selected example…";
      element("demo-status").replaceChildren();
      element("demo-summary").hidden = true;
      element("demo-json").hidden = true;
      const job = await api("/demo/jobs/" + demoCase.id, { method: "POST" });
      demoJob = job.job_id;
      showDemoJob(job);
    }
    await pollDemo();
  } catch (error) {
    if (demoJob !== null) element("demo-retry").hidden = false;
    element("demo-progress").textContent = error.message;
    throw error;
  } finally {
    element("demo-run").disabled = false;
    for (const button of element("demo-choices").children) button.disabled = false;
  }
}

async function loadWorkspace() {
  if (!catalog.size) renderCatalog(await api("/functions"));
  await Promise.all([refresh(), refreshWorkflows()]);
}

async function initialize() {
  const session = await api("/session");
  mode = session.mode;
  signedIn = Boolean(session.signed_in);
  canSignIn = Boolean(session.sign_in_enabled);
  element("connect-form").hidden = mode !== "local";
  element("workspace").hidden = mode !== "local" && !signedIn;
  element("public-demo").hidden = mode !== "public" || signedIn;
  element("public-footer").hidden = mode !== "public";
  element("sign-in").hidden = !session.sign_in_enabled || signedIn;
  setConnected(signedIn);
  if (mode === "public") {
    const outcome = new URLSearchParams(location.search).get("sign_in");
    if (outcome) {
      notice("Sign-in could not finish. Try again or run a public example.", true);
      history.replaceState({}, "", "/");
    }
    await loadCases();
    if (signedIn) await loadWorkspace();
  }
}

element("connect-form").addEventListener("submit", run(async () => {
  const connectButton = element("connect-button");
  connectButton.disabled = true;
  token = element("token").value.trim();
  generation += 1;
  try {
    await loadWorkspace();
    element("token").value = "";
    setConnected(true);
  } catch (error) {
    resetConnection();
    throw error;
  } finally {
    connectButton.disabled = false;
  }
}));
element("disconnect-button").addEventListener("click", run(resetConnection));
element("function").addEventListener("change", updateFunction);
element("workflows").addEventListener("change", syncWorkflowButtons);
element("refresh").addEventListener("click", run(loadWorkspace));
element("demo-run").addEventListener("click", run(() => runDemo(true)));
element("demo-retry").addEventListener("click", run(() => runDemo(false)));
element("sign-out").addEventListener("click", run(async () => {
  await api("/auth/logout", { method: "POST" });
  location.replace("/");
}));
element("execute-form").addEventListener("submit", run(() => queue("/execute", {
  function_name: element("function").value, payload: parseInput("payload"),
})));
element("workflow-form").addEventListener("submit", run(async () => {
  const workflow = await api("/user-functions", {
    method: "POST", body: { name: element("workflow-name").value, steps: parseInput("workflow-steps") },
  });
  element("workflow-name").value = "";
  await refreshWorkflows(workflow.id);
  notice("Workflow saved.");
}));
element("workflow-run").addEventListener("click", run(() => queue(
  "/user-functions/" + element("workflows").value + "/execute", { payload: parseInput("payload") },
)));
element("workflow-delete").addEventListener("click", run(async () => {
  const select = element("workflows");
  if (!window.confirm("Delete workflow " + select.selectedOptions[0].textContent + "?")) return;
  await api("/user-functions/" + select.value, { method: "DELETE" });
  await refreshWorkflows("");
  notice("Workflow deleted.");
}));
window.setInterval(async () => {
  if (!(token || signedIn) || document.hidden) return;
  try {
    await refresh();
  } catch (error) {
    if (error.name !== "AbortError") notice(error.message, true);
  }
}, 2500);

initialize().catch((error) => {
  element("connection").textContent = "Unavailable";
  notice(error.message + " Reload this page to retry.", true);
});
