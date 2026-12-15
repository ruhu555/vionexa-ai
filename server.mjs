import { createReadStream } from "node:fs";
import { stat } from "node:fs/promises";
import { createServer } from "node:http";
import { resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const ROOT = fileURLToPath(new URL(".", import.meta.url));
const PUBLIC_DIR = resolve(ROOT, "public");
const RUNWAY_API = "https://api.dev.runwayml.com";
const RUNWAY_API_VERSION = "2024-11-06";
const MAX_BODY_BYTES = 16 * 1024;
const MAX_PROMPT_LENGTH = 1000;

const staticFiles = new Map([
  ["/", ["index.html", "text/html; charset=utf-8"]],
  ["/app.js", ["app.js", "text/javascript; charset=utf-8"]],
  ["/styles.css", ["styles.css", "text/css; charset=utf-8"]],
]);

class HttpError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

function sendJson(response, status, data) {
  response.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
  });
  response.end(JSON.stringify(data));
}

async function readJson(request) {
  if (!request.headers["content-type"]?.includes("application/json")) {
    throw new HttpError(415, "Send this request as JSON.");
  }

  const chunks = [];
  let size = 0;
  for await (const chunk of request) {
    size += chunk.length;
    if (size > MAX_BODY_BYTES) {
      throw new HttpError(413, "The request is too large.");
    }
    chunks.push(chunk);
  }

  try {
    return JSON.parse(Buffer.concat(chunks).toString("utf8"));
  } catch {
    throw new HttpError(400, "The request body must be valid JSON.");
  }
}

function validateGeneration(input) {
  const prompt = typeof input?.prompt === "string" ? input.prompt.trim() : "";
  const duration = Number(input?.duration);
  const ratio = input?.ratio;

  if (!prompt) {
    throw new HttpError(400, "Add a prompt describing the video you want.");
  }
  if (prompt.length > MAX_PROMPT_LENGTH) {
    throw new HttpError(400, `Keep your prompt to ${MAX_PROMPT_LENGTH} characters or fewer.`);
  }
  if (!Number.isInteger(duration) || duration < 2 || duration > 10) {
    throw new HttpError(400, "Choose a video length from 2 to 10 seconds.");
  }
  if (ratio !== "1280:720" && ratio !== "720:1280") {
    throw new HttpError(400, "Choose landscape or portrait format.");
  }

  return { prompt, duration, ratio };
}

function runwayErrorMessage(body, status) {
  const message = body && typeof body === "object"
    ? body.error?.message ?? body.message
    : undefined;
  if (typeof message === "string" && message.trim()) {
    return `Runway API error: ${message}`;
  }
  if (status === 401 || status === 403) {
    return "Runway rejected the API secret or this account is not allowed to generate videos. Check your Runway API access.";
  }
  return `Runway could not complete the request (HTTP ${status}).`;
}

function createRunwayClient(apiKey, fetchImpl) {
  return async (path, options = {}) => {
    if (!apiKey) {
      throw new HttpError(503, "Video generation is not configured. Set RUNWAYML_API_SECRET on the server.");
    }

    let response;
    try {
      response = await fetchImpl(`${RUNWAY_API}${path}`, {
        ...options,
        headers: {
          Authorization: `Bearer ${apiKey}`,
          "X-Runway-Version": RUNWAY_API_VERSION,
          ...(options.headers ?? {}),
        },
        signal: AbortSignal.timeout(30_000),
      });
    } catch (error) {
      if (error?.name === "TimeoutError" || error?.name === "AbortError") {
        throw new HttpError(504, "Runway took too long to respond. Please try again.");
      }
      throw new HttpError(502, "Could not reach Runway. Check your connection and try again.");
    }

    let body;
    try {
      body = await response.json();
    } catch {
      if (!response.ok) {
        throw new HttpError(502, runwayErrorMessage(null, response.status));
      }
      throw new HttpError(502, "Runway returned an unexpected response.");
    }

    if (!response.ok) {
      throw new HttpError(502, runwayErrorMessage(body, response.status));
    }
    return body;
  };
}

async function serveStatic(pathname, response) {
  const entry = staticFiles.get(pathname);
  if (!entry) {
    sendJson(response, 404, { error: "Not found." });
    return;
  }

  const [filename, contentType] = entry;
  const filePath = resolve(PUBLIC_DIR, filename);
  try {
    await stat(filePath);
  } catch {
    sendJson(response, 404, { error: "Not found." });
    return;
  }

  response.writeHead(200, {
    "Content-Type": contentType || `application/octet-stream`,
    "Cache-Control": "no-cache",
    "X-Content-Type-Options": "nosniff",
  });
  createReadStream(filePath).pipe(response);
}

export function createAppServer({
  apiKey = process.env.RUNWAYML_API_SECRET,
  fetchImpl = fetch,
} = {}) {
  const runwayRequest = createRunwayClient(apiKey, fetchImpl);

  return createServer(async (request, response) => {
    const url = new URL(request.url, "http://localhost");
    response.setHeader("Referrer-Policy", "strict-origin-when-cross-origin");
    response.setHeader("X-Frame-Options", "DENY");
    response.setHeader("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' https:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'");

    try {
      if (request.method === "GET" && url.pathname === "/api/health") {
        sendJson(response, 200, { configured: Boolean(apiKey) });
        return;
      }

      if (request.method === "POST" && url.pathname === "/api/generations") {
        const generation = validateGeneration(await readJson(request));
        const task = await runwayRequest("/v1/text_to_video", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            model: "gen4.5",
            promptText: generation.prompt,
            ratio: generation.ratio,
            duration: generation.duration,
          }),
        });
        if (typeof task.id !== "string" || !task.id) {
          throw new HttpError(502, "Runway did not return a video task ID.");
        }
        sendJson(response, 202, { id: task.id, status: task.status ?? "PENDING" });
        return;
      }

      const taskMatch = url.pathname.match(/^\/api\/generations\/([A-Za-z0-9_-]+)$/);
      if (request.method === "GET" && taskMatch) {
        const task = await runwayRequest(`/v1/tasks/${encodeURIComponent(taskMatch[1])}`);
        sendJson(response, 200, task);
        return;
      }

      if (request.method === "GET") {
        await serveStatic(url.pathname, response);
        return;
      }

      sendJson(response, 405, { error: "Method not allowed." });
    } catch (error) {
      const status = error instanceof HttpError ? error.status : 500;
      const message = error instanceof HttpError ? error.message : "Something went wrong on the server.";
      if (status === 500) {
        console.error(error);
      }
      if (!response.headersSent) {
        sendJson(response, status, { error: message });
      } else {
        response.destroy();
      }
    }
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  const server = createAppServer();
  const host = process.env.HOST ?? "127.0.0.1";
  const port = Number(process.env.PORT ?? 3000);
  server.listen(port, host, () => {
    console.log(`Vionexa AI is running at http://${host}:${port}`);
  });
}
