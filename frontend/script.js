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
}

async function api(path, { method = "GET", body } = {}) {
  const current = generation;
  const headers = { Authorization: "Bearer " + token };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch("/api" + path, {
    method, headers, body: body === undefined ? undefined : JSON.stringify(body),
    signal: AbortSignal.timeout(9000),
  });
  const data = await response.json();
  if (current !== generation) throw new DOMException("Connection changed", "AbortError");
  if (!response.ok) throw new Error(data.error || "Request failed (" + response.status + ")");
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
  const available = Boolean(token && element("workflows").value);
  element("workflow-run").disabled = !available;
  element("workflow-delete").disabled = !available;
}

function setConnected(connected) {
  const connection = element("connection");
  connection.textContent = connected ? "Connected" : "Disconnected";
  connection.dataset.state = connected ? "connected" : "";
  for (const id of ["function", "run-button", "refresh", "workflows", "workflow-save"]) {
    element(id).disabled = !connected;
  }
  element("connect-button").hidden = connected;
  element("token").disabled = connected;
  element("connect-form").dataset.connected = String(connected);
  element("disconnect-button").hidden = !connected;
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
  element("payload").value = JSON.stringify(presets[name] || {}, null, 2);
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
  if (!token || refreshBusy) return;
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
  const job = await api(path, { method: "POST", body: data });
  await selectJob(job.job_id);
  await refresh();
}

element("connect-form").addEventListener("submit", run(async () => {
  const connectButton = element("connect-button");
  connectButton.disabled = true;
  token = element("token").value.trim();
  generation += 1;
  try {
    renderCatalog(await api("/functions"));
    await Promise.all([refresh(), refreshWorkflows()]);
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
element("refresh").addEventListener("click", run(refresh));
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
  if (!token || document.hidden) return;
  try {
    await refresh();
  } catch (error) {
    if (error.name !== "AbortError") notice(error.message, true);
  }
}, 2500);
