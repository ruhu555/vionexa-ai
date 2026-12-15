import assert from "node:assert/strict";
import { afterEach, test } from "node:test";
import { createAppServer } from "../server.mjs";

const servers = new Set();

async function startServer(options) {
  const server = createAppServer(options);
  servers.add(server);
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", resolve);
  });
  return `http://127.0.0.1:${server.address().port}`;
}

afterEach(async () => {
  await Promise.all([...servers].map((server) => new Promise((resolve) => server.close(resolve))));
  servers.clear();
});

test("health reports whether Runway is configured", async () => {
  const baseUrl = await startServer({ apiKey: "" });
  const response = await fetch(`${baseUrl}/api/health`);
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), { configured: false });
});

test("generation validates input before calling Runway", async () => {
  let called = false;
  const baseUrl = await startServer({
    apiKey: "test-secret",
    fetchImpl: async () => {
      called = true;
      throw new Error("should not be called");
    },
  });

  const response = await fetch(`${baseUrl}/api/generations`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ prompt: " ", duration: 4, ratio: "1280:720" }),
  });

  assert.equal(response.status, 400);
  assert.match((await response.json()).error, /prompt/i);
  assert.equal(called, false);
});

test("generation uses the server secret and returns a task ID", async () => {
  let request;
  const baseUrl = await startServer({
    apiKey: "test-secret",
    fetchImpl: async (url, options) => {
      request = { url, options };
      return Response.json({ id: "task_123", status: "PENDING" }, { status: 200 });
    },
  });

  const response = await fetch(`${baseUrl}/api/generations`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ prompt: "A quiet ocean at dawn", duration: 6, ratio: "1280:720" }),
  });

  assert.equal(response.status, 202);
  assert.deepEqual(await response.json(), { id: "task_123", status: "PENDING" });
  assert.equal(request.url, "https://api.dev.runwayml.com/v1/text_to_video");
  assert.equal(request.options.headers.Authorization, "Bearer test-secret");
  assert.equal(request.options.headers["X-Runway-Version"], "2024-11-06");
  assert.deepEqual(JSON.parse(request.options.body), {
    model: "gen4.5",
    promptText: "A quiet ocean at dawn",
    ratio: "1280:720",
    duration: 6,
  });
});

test("task status is fetched through the server", async () => {
  let request;
  const baseUrl = await startServer({
    apiKey: "test-secret",
    fetchImpl: async (url, options) => {
      request = { url, options };
      return Response.json({ id: "task_123", status: "SUCCEEDED", output: ["https://cdn.example/video.mp4"] });
    },
  });

  const response = await fetch(`${baseUrl}/api/generations/task_123`);
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), {
    id: "task_123",
    status: "SUCCEEDED",
    output: ["https://cdn.example/video.mp4"],
  });
  assert.equal(request.url, "https://api.dev.runwayml.com/v1/tasks/task_123");
});
