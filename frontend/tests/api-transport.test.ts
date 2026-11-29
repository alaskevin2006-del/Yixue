/** Transport-only loopback fixtures, not business-backend acceptance. */
import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { once } from "node:events";
import { api } from "../src/api/client";
import {
  apiFetch,
  ApiError,
  setUnauthorizedHandler,
} from "../src/api/transport";
import { getFileContentByToken } from "../src/api/generated/api";

const seen: {
  url: string;
  method: string;
  key?: string;
  body: unknown;
  range?: string;
}[] = [];
let unauthorized = 0;
const bytes = Buffer.from([0, 255, 128, 65]);
const server = createServer(async (req, res) => {
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  const text = Buffer.concat(chunks).toString();
  seen.push({
    url: req.url!,
    method: req.method!,
    key: req.headers["idempotency-key"] as string | undefined,
    body: text ? JSON.parse(text) : null,
    range: req.headers.range,
  });
  if (req.url!.startsWith("/api/v1/file-content/")) {
    res.writeHead(206, { "Content-Type": "application/octet-stream" });
    res.end(bytes);
    return;
  }
  res.setHeader("Content-Type", "application/json");
  if (req.url === "/api/v1/auth/me" || req.url === "/api/v1/private") {
    res.statusCode = 401;
    res.end(
      JSON.stringify({
        code: "UNAUTHENTICATED",
        message: "需要登录",
        data: null,
      }),
    );
    return;
  }
  if (req.url === "/api/v1/malformed") {
    res.end(JSON.stringify("not an envelope"));
    return;
  }
  if (req.url === "/api/v1/missing-data") {
    res.end(JSON.stringify({ code: "OK", message: "success" }));
    return;
  }
  res.end(JSON.stringify({ code: "OK", message: "success", data: null }));
});
const nativeFetch = globalThis.fetch;
before(async () => {
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const address = server.address();
  assert(address && typeof address === "object");
  // Resolve browser-relative URLs only; every response still comes over real HTTP.
  globalThis.fetch = (input, options) => {
    assert.equal(options?.credentials, "same-origin");
    return nativeFetch(
      new URL(String(input), `http://127.0.0.1:${address.port}`),
      options,
    );
  };
  setUnauthorizedHandler(() => unauthorized++);
});
after(async () => {
  globalThis.fetch = nativeFetch;
  server.close();
  await once(server, "close");
});

test("generated calls emit repeated keys and preserve null success data", async () => {
  await api.resources(
    "college_ids=a&college_ids=b&grades=1&grades=2&semesters=first&semesters=second&years=2025&years=2026",
  );
  const query = new URL(seen.at(-1)!.url, "http://local").searchParams;
  assert.deepEqual(query.getAll("college_ids"), ["a", "b"]);
  assert.deepEqual(query.getAll("grades"), ["1", "2"]);
  assert.deepEqual(query.getAll("semesters"), ["first", "second"]);
  assert.deepEqual(query.getAll("years"), ["2025", "2026"]);
  assert.equal(await api.logout(), null);
  assert.equal(await api.cancelUpload("upload/id"), null);
  assert.equal(seen.at(-1)!.url, "/api/v1/uploads/upload%2Fid");
});

test("auth401 is an empty session; protected401 invalidates; malformed envelopes fail", async () => {
  assert.equal(await api.session(), null);
  assert.equal(unauthorized, 0);
  await assert.rejects(
    apiFetch("/api/v1/private"),
    (error: unknown) =>
      error instanceof ApiError &&
      error.status === 401 &&
      error.code === "UNAUTHENTICATED",
  );
  assert.equal(unauthorized, 1);
  for (const path of ["malformed", "missing-data"])
    await assert.rejects(apiFetch(`/api/v1/${path}`), ApiError);
});

test("generated requests retain idempotency, JSON nulls, and original binary bytes", async () => {
  await api.createResource(
    {
      title: "fixture",
      college_ids: ["a"],
      course_id: "c",
      type_id: "t",
      grades: [],
      semester: null,
      year: null,
      source: null,
      version: null,
      description: null,
      file_ids: ["f"],
      request_id: null,
      share_confirmed: true,
    },
    "repeatable-key",
  );
  const posted = seen.at(-1)!;
  assert.equal(posted.method, "POST");
  assert.equal(posted.key, "repeatable-key");
  assert.equal((posted.body as { semester: unknown }).semester, null);
  const blob = await getFileContentByToken("synthetic-token", {
    headers: { Range: "bytes=0-3" },
  });
  assert.deepEqual(Buffer.from(await blob.arrayBuffer()), bytes);
  assert.equal(seen.at(-1)!.range, "bytes=0-3");
});
