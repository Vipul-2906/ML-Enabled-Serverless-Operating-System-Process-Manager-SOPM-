import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { setTimeout as delay } from "node:timers/promises";

const base = process.env.SOPM_URL || "http://127.0.0.1:" + (process.env.SOPM_PORT || "8080");
const token = process.env.SOPM_API_TOKEN;
const otherToken = process.env.SOPM_SMOKE_SECOND_TOKEN;
assert.ok(token, "Set SOPM_API_TOKEN or load .env");

async function request(path, { method = "GET", body, auth = token, expect = 200 } = {}) {
  const headers = {};
  if (auth) headers.Authorization = "Bearer " + auth;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(base + path, {
    method, headers, body: body === undefined ? undefined : JSON.stringify(body),
    signal: AbortSignal.timeout(8000),
  });
  assert.equal(response.status, expect, method + " " + path);
  if (!path.startsWith("/api/") && path !== "/ready") return response;
  return response.json();
}

async function waitForJob(id) {
  for (let attempt = 0; attempt < 60; attempt += 1) {
    const job = await request("/api/status/" + id);
    if (job.status === "completed" || job.status === "failed") return job;
    await delay(500);
  }
  throw new Error("Timed out waiting for job " + id);
}

async function submit(functionName, payload) {
  const submission = await request("/api/execute", {
    method: "POST", body: { function_name: functionName, payload }, expect: 201,
  });
  return waitForJob(submission.job_id);
}

await request("/ready");
const dashboard = await request("/");
assert.match(await dashboard.text(), /Serverless operations/);
assert.match(dashboard.headers.get("content-security-policy"), /frame-ancestors 'none'/);
await request("/assets/script.js");
await request("/api/functions", { auth: null, expect: 401 });
const catalog = await request("/api/functions");
assert.equal(catalog.total_functions, Object.values(catalog.categories).flat().length);
assert.ok(catalog.categories.text_analysis.some(({ name }) => name === "language_detector"));
assert.ok(!catalog.categories.utilities.some(({ name }) => name === "password_generator"));
await request("/api/jobs?limit=101", { expect: 400 });
await request("/api/execute", { method: "POST", body: [], expect: 400 });
await request("/api/execute", { method: "POST", body: { function_name: "not_registered" }, expect: 404 });
await request("/api/execute", { method: "POST", body: { function_name: "word_counter", payload: { text: "a\u0000b" } }, expect: 400 });
await request("/api/execute", {
  method: "POST", body: { function_name: "word_counter", payload: { text: "a".repeat(25000) } }, expect: 413,
});
await request("/api/user-functions", { method: "POST", body: { name: "source", code: "print(1)" }, expect: 400 });

const prime = await submit("prime_checker", { number: 97 });
assert.equal(prime.status, "completed");
assert.equal(prime.result.result.is_prime, true);

const language = await submit("language_detector", {
  text: "Bonjour à tous. Ceci est une démonstration de la détection de langue.",
});
assert.equal(language.status, "completed");
assert.equal(language.result.result.language, "fr");

const unicode = await submit("text_statistics", { text: "日本語".repeat(2200) });
assert.equal(unicode.status, "completed");
assert.equal(unicode.result.result.characters, 6600);

const sentiment = await submit("sentiment_analysis", { text: "I loved the fast and friendly service." });
assert.equal(sentiment.status, "completed");
assert.ok(sentiment.result.result.polarity > 0);

const csv = await submit("csv_parser", { csv_data: "name,score\nAsha,72\n" });
assert.equal(csv.status, "completed");
assert.equal(csv.result.result.head[0].score, 72);

const qr = await submit("qr_code_generator", { text: "https://www.gutenberg.org/ebooks/800" });
assert.equal(qr.status, "completed");
const png = Buffer.from(qr.result.result.qr_code_base64, "base64");
assert.equal(png.subarray(0, 8).toString("hex"), "89504e470d0a1a0a");
assert.ok(png.length > 8);

const failed = await submit("factorial_calculator", { number: 1001 });
assert.equal(failed.status, "failed");
assert.match(failed.result.error, /1000/);

const workflowSpec = {
  name: "Smoke workflow " + randomUUID(),
  steps: [
    { function_name: "text_reverser" },
    { function_name: "word_counter", from_previous: { text: "reversed" } },
  ],
};
const workflow = await request("/api/user-functions", { method: "POST", body: workflowSpec, expect: 201 });
const path = "/api/user-functions/" + workflow.id;
try {
  assert.equal((await request(path)).name, workflow.name);
  await request("/api/user-functions", { method: "POST", body: workflowSpec, expect: 409 });
  const submitted = await request(path + "/execute", {
    method: "POST", body: { payload: { text: "hello world" } }, expect: 201,
  });
  const completed = await waitForJob(submitted.job_id);
  assert.equal(completed.status, "completed");
  assert.equal(completed.result.steps[0].result.reversed, "dlrow olleh");
  assert.equal(completed.result.result.total_words, 2);

  if (otherToken) {
    await request(path, { auth: otherToken, expect: 404 });
    await request(path, { method: "DELETE", auth: otherToken, expect: 404 });
    await request("/api/status/" + completed.job_id, { auth: otherToken, expect: 404 });
    const otherJobs = await request("/api/jobs", { auth: otherToken });
    assert.ok(!otherJobs.jobs.some(({ job_id }) => job_id === completed.job_id));
    console.log("Verified access isolation with a second owner");
  }
} finally {
  await request(path, { method: "DELETE" });
}
await request(path, { expect: 404 });
const history = await request("/api/jobs?status=completed&limit=100");
assert.ok(history.jobs.some(({ job_id }) => job_id === language.job_id));
const stats = await request("/api/stats");
assert.ok(stats.status_counts.completed >= 5);
assert.ok(stats.status_counts.failed >= 1);
assert.ok(Number.isFinite(stats.average_execution_time_ms));

console.log(`Passed dashboard, API, workflow, validation, failure state, and stats checks (${catalog.total_functions} enabled functions).`);
