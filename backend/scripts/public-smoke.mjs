import assert from "node:assert/strict";
import { setTimeout as delay } from "node:timers/promises";

const origin = process.env.SOPM_PUBLIC_URL;
assert.ok(origin?.startsWith("https://"), "Set SOPM_PUBLIC_URL to the configured HTTPS origin");
const base = process.env.SOPM_TEST_URL || origin;

function session() {
  let cookie = "";
  return {
    get cookie() { return cookie; },
    async request(path, { method = "GET", expected = 200, body, requestOrigin = origin } = {}) {
      const headers = {};
      if (cookie) headers.Cookie = cookie;
      if (requestOrigin && method === "POST") headers.Origin = requestOrigin;
      if (body !== undefined) headers["Content-Type"] = "application/json";
      const response = await fetch(base + path, {
        method, headers, body: body === undefined ? undefined : JSON.stringify(body),
        redirect: "manual", signal: AbortSignal.timeout(8000),
      });
      assert.equal(response.status, expected, method + " " + path);
      const header = response.headers.get("set-cookie");
      if (header) {
        assert.match(header, /^__Host-sopm=/);
        assert.match(header, /; Secure/i);
        assert.match(header, /; HttpOnly/i);
        assert.match(header, /; SameSite=Lax/i);
        cookie = header.split(";", 1)[0];
      }
      const type = response.headers.get("content-type");
      return { data: type?.includes("application/json") ? await response.json() : await response.text(), response };
    },
  };
}

async function waitForJob(guest, id) {
  for (let attempt = 0; attempt < 62; attempt += 1) {
    const { data } = await guest.request("/api/demo/jobs/" + id);
    if (data.status === "completed" || data.status === "failed") return data;
    await delay(500);
  }
  throw new Error("Timed out waiting for demo job " + id);
}

async function submit(guest, caseId) {
  const { data } = await guest.request("/api/demo/jobs/" + caseId, { method: "POST", expected: 201 });
  return data.job_id;
}

const guest = session();
const second = session();
await guest.request("/ready");
const { data: page, response } = await guest.request("/");
assert.match(page, /Try a live job/);
assert.match(response.headers.get("strict-transport-security"), /max-age=/);
const info = await guest.request("/api/session");
assert.equal(info.data.mode, "public");
assert.equal(info.data.signed_in, false);
assert.equal(info.response.headers.get("cache-control"), "no-store");
await guest.request("/api/functions", { expected: 401 });
await guest.request("/api/user-functions", { expected: 401 });
await guest.request("/api/execute", { method: "POST", body: { function_name: "word_counter" }, expected: 401 });
await guest.request("/api/demo/jobs/language", { method: "POST", requestOrigin: "https://other.example", expected: 403 });
await guest.request("/api/demo/jobs/language", { method: "POST", requestOrigin: null, expected: 403 });
await guest.request("/api/demo/jobs/language", { method: "POST", body: { payload: {} }, expected: 400 });
await guest.request("/api/demo/jobs/unknown", { method: "POST", expected: 404 });
assert.equal(guest.cookie, "", "Rejected requests must not issue a guest cookie");

const { data: catalog } = await guest.request("/api/demo/cases");
assert.deepEqual(catalog.cases.map(({ id }) => id), ["language", "sentiment", "csv"]);
assert.ok(catalog.cases.every(({ source }) => source.url.startsWith("https://")));
const languageId = await submit(guest, "language");
assert.ok(guest.cookie);
await second.request("/api/demo/jobs/" + languageId, { expected: 401 });
const otherJob = await submit(second, "csv");
await second.request("/api/demo/jobs/" + languageId, { expected: 404 });
await guest.request("/api/demo/jobs/" + otherJob, { expected: 404 });
assert.equal((await waitForJob(guest, languageId)).result.result.language, "fr");
const otherResult = await waitForJob(second, otherJob);
assert.equal(otherResult.result.result.head[0].residents_2020, 733391);
const sentiment = await waitForJob(guest, await submit(guest, "sentiment"));
assert.ok(sentiment.result.result.polarity > 0);
assert.equal((await waitForJob(guest, await submit(guest, "csv"))).result.result.row_count, 3);
await waitForJob(guest, await submit(guest, "language"));

// This check stays deterministic when the start of the test straddles a minute boundary.
const burst = await Promise.all(Array.from({ length: 6 }, async () => {
  const reply = await fetch(base + "/api/demo/jobs/language", {
    method: "POST", headers: { Origin: origin, Cookie: guest.cookie }, signal: AbortSignal.timeout(8000),
  });
  const body = await reply.json();
  assert.ok([201, 429].includes(reply.status), "Burst must be queued or rate-limited");
  if (reply.status === 429) assert.match(reply.headers.get("retry-after"), /^\d+$/);
  return { status: reply.status, id: body.job_id };
}));
assert.ok(burst.some(({ status }) => status === 429));
for (const item of burst) {
  if (item.status === 201) assert.equal((await waitForJob(guest, item.id)).status, "completed");
}
await guest.request("/ready");
console.log("Public smoke passed for HTTPS-only cookies, origin checks, guest isolation, all three sourced examples, and burst limits.");
