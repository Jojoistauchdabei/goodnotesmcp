// goodnotesmcp — online MCP API for Claude (MCP Streamable HTTP, stateless).
//
// Reuses the pure-Python `goodnotes` document codec by running it inside
// Pyodide (Python/WASM) in the Deno edge runtime. Documents are passed in and
// out as base64 `.goodnotes` files; nothing is persisted server-side.

import { loadPyodide, type PyodideInterface } from "npm:pyodide@0.27.2";

const SERVER_NAME = "goodnotesmcp";
const SERVER_VERSION = "0.1.0";
const PROTOCOL_VERSION = "2025-03-26";

// Pure-Python sources are fetched from the GitHub repo at cold start.
const PY_BASE_URL =
  Deno.env.get("GOODNOTES_PY_BASE_URL") ??
  "https://raw.githubusercontent.com/Jojoistauchdabei/goodnotesmcp/main";
const PY_PACKAGE_FILES = ["__init__.py", "model.py", "paper.py", "lz4_block.py"];
const PY_DISPATCH_URL =
  `${PY_BASE_URL}/supabase/functions/goodnotes-mcp/dispatch.py`;

async function fetchText(url: string): Promise<string> {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`fetch ${url} -> ${res.status}`);
  return await res.text();
}

const CORS_HEADERS: Record<string, string> = {
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET, POST, DELETE, OPTIONS",
  "access-control-allow-headers":
    "content-type, mcp-protocol-version, mcp-session-id, x-session-id, openai-session-id, sessionid, access-control-request-private-network, x-mcp-client, mcp-client, x-mcp-host, mcp-host, x-mcp-app, mcp-app",
  "access-control-expose-headers": "mcp-session-id",
  "vary": "Origin",
};

const PAPER_TEMPLATE_DESC =
  "Paper template (blank, dotted, squared, narrow_ruled, wide_ruled).";
const PAPER_COLOR_DESC = "Paper color (white, yellow, black).";

const TOOLS = [
  {
    name: "create_notebook",
    title: "Create GoodNotes notebook",
    description:
      "Create a new GoodNotes document. Returns `document_base64` (the .goodnotes file as base64) plus `info`.",
    inputSchema: {
      type: "object",
      properties: {
        title: { type: "string", description: "Title of the notebook." },
        template: { type: "string", description: PAPER_TEMPLATE_DESC, default: "blank" },
        color: { type: "string", description: PAPER_COLOR_DESC, default: "white" },
        pages: { type: "integer", description: "Number of pages to create.", default: 1, minimum: 1 },
      },
      required: ["title"],
      additionalProperties: false,
    },
    annotations: { readOnlyHint: false, destructiveHint: false, openWorldHint: false },
  },
  {
    name: "open_notebook",
    title: "Open GoodNotes notebook",
    description: "Open a GoodNotes document and return its structure (pages, items, outline, problems).",
    inputSchema: {
      type: "object",
      properties: {
        document_base64: { type: "string", description: "A .goodnotes file as base64." },
      },
      required: ["document_base64"],
      additionalProperties: false,
    },
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
  },
  {
    name: "read_page",
    title: "Read GoodNotes page",
    description: "Read the content of a single page of a GoodNotes document.",
    inputSchema: {
      type: "object",
      properties: {
        document_base64: { type: "string", description: "A .goodnotes file as base64." },
        page_number: { type: "integer", description: "1-based page number.", minimum: 1 },
      },
      required: ["document_base64", "page_number"],
      additionalProperties: false,
    },
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
  },
  {
    name: "add_page",
    title: "Add GoodNotes page",
    description: "Add a new page to a GoodNotes document. Returns updated `document_base64`.",
    inputSchema: {
      type: "object",
      properties: {
        document_base64: { type: "string", description: "A .goodnotes file as base64." },
        title: { type: ["string", "null"], description: "Optional title for the document." },
        template: { type: "string", description: PAPER_TEMPLATE_DESC, default: "blank" },
        color: { type: "string", description: PAPER_COLOR_DESC, default: "white" },
      },
      required: ["document_base64"],
      additionalProperties: false,
    },
    annotations: { readOnlyHint: false, destructiveHint: false, openWorldHint: false },
  },
  {
    name: "add_text",
    title: "Add GoodNotes text",
    description: "Add a text box to a page of a GoodNotes document. Returns updated `document_base64`.",
    inputSchema: {
      type: "object",
      properties: {
        document_base64: { type: "string", description: "A .goodnotes file as base64." },
        page_number: { type: "integer", description: "1-based page number.", minimum: 1 },
        text: { type: "string", description: "Text to write." },
        x: { type: "number", description: "Origin x in page units.", default: 60 },
        y: { type: "number", description: "Origin y in page units.", default: 60 },
        width: { type: "number", description: "Box width in page units.", default: 250 },
        font_size: { type: "number", description: "Font size in points.", default: 24 },
        bold: { type: "boolean", description: "Whether the text is bold.", default: false },
        font: { type: "string", description: "Font name (e.g. Helvetica Neue, Caveat).", default: "Helvetica Neue" },
      },
      required: ["document_base64", "page_number", "text"],
      additionalProperties: false,
    },
    annotations: { readOnlyHint: false, destructiveHint: false, openWorldHint: false },
  },
  {
    name: "add_stroke",
    title: "Add GoodNotes ink stroke",
    description: "Add an ink stroke to a page of a GoodNotes document. Returns updated `document_base64`.",
    inputSchema: {
      type: "object",
      properties: {
        document_base64: { type: "string", description: "A .goodnotes file as base64." },
        page_number: { type: "integer", description: "1-based page number.", minimum: 1 },
        commands: {
          type: "array",
          description:
            'Stroke commands, e.g. [["M",60,100],["L",200,50],["Q",100,80,150,120]]. M=move, L=line, Q=quadratic.',
          items: { type: "array" },
        },
        color: {
          type: ["array", "null"],
          description: "RGBA color as four floats (0..1).",
          items: { type: "number" },
          default: [0, 0, 0, 1],
        },
        thickness: { type: "number", description: "Stroke thickness in page units.", default: 1.5 },
      },
      required: ["document_base64", "page_number", "commands"],
      additionalProperties: false,
    },
    annotations: { readOnlyHint: false, destructiveHint: false, openWorldHint: false },
  },
  {
    name: "save_notebook",
    title: "Save / validate GoodNotes notebook",
    description:
      "Re-serialize a GoodNotes document, validate it, and return a clean `document_base64` plus `problems`.",
    inputSchema: {
      type: "object",
      properties: {
        document_base64: { type: "string", description: "A .goodnotes file as base64." },
      },
      required: ["document_base64"],
      additionalProperties: false,
    },
    annotations: { readOnlyHint: false, destructiveHint: false, openWorldHint: false },
  },
];

// ---------------------------------------------------------------- Pyodide ---

let pyPromise: Promise<PyodideInterface> | null = null;

// Pyodide's bundled python_stdlib.zip isn't always readable inside the edge
// runtime; download it from the CDN into a writable temp dir.
async function ensurePythonStdlib(): Promise<string> {
  const dir = "/tmp/pyodide-cdn";
  const target = `${dir}/python_stdlib.zip`;
  try {
    await Deno.stat(target);
    return target;
  } catch {
    // not cached yet
  }
  await Deno.mkdir(dir, { recursive: true });
  const res = await fetch(
    "https://cdn.jsdelivr.net/pyodide/v0.27.2/full/python_stdlib.zip",
  );
  if (!res.ok) throw new Error(`fetch python_stdlib.zip -> ${res.status}`);
  await Deno.writeFile(target, new Uint8Array(await res.arrayBuffer()));
  return target;
}

async function initPyodide(): Promise<PyodideInterface> {
  const py = await loadPyodide({ stdLibURL: await ensurePythonStdlib() });
  const FS = (py as unknown as { FS: PyFS }).FS;
  try {
    FS.mkdirTree("/gnpkg/goodnotes");
  } catch {
    // already exists
  }
  const sources = await Promise.all(
    PY_PACKAGE_FILES.map(async (name) => [
      name,
      await fetchText(`${PY_BASE_URL}/goodnotes/${name}`),
    ] as const),
  );
  for (const [name, source] of sources) {
    FS.writeFile(`/gnpkg/goodnotes/${name}`, source);
  }
  FS.writeFile("/gnpkg/dispatch.py", await fetchText(PY_DISPATCH_URL));
  await py.runPythonAsync(
    'import sys; sys.path.insert(0, "/gnpkg"); import dispatch',
  );
  return py;
}

interface PyFS {
  mkdirTree(path: string): void;
  writeFile(path: string, data: string): void;
}

function getPy(): Promise<PyodideInterface> {
  if (!pyPromise) pyPromise = initPyodide();
  return pyPromise;
}

async function callTool(name: string, args: Record<string, unknown>): Promise<unknown> {
  const py = await getPy();
  py.globals.set("__tool_name", name);
  py.globals.set("__args_json", JSON.stringify(args ?? {}));
  try {
    const resultJson = await py.runPythonAsync(
      "dispatch.dispatch(__tool_name, __args_json)",
    );
    const text = String(resultJson);
    // Tools return JSON strings or plain text; pass plain text through.
    try {
      return JSON.parse(text);
    } catch {
      return text;
    }
  } finally {
    py.globals.delete("__tool_name");
    py.globals.delete("__args_json");
  }
}

// ------------------------------------------------------------ MCP protocol ---

interface JsonRpcRequest {
  jsonrpc?: string;
  id?: string | number | null;
  method?: string;
  params?: Record<string, unknown>;
}

function jsonRpcResult(id: string | number | null, result: unknown): JsonRpcResponse {
  return { jsonrpc: "2.0", id, result };
}

function jsonRpcError(id: string | number | null, code: number, message: string): JsonRpcResponse {
  return { jsonrpc: "2.0", id, error: { code, message } };
}

interface JsonRpcResponse {
  jsonrpc: string;
  id: string | number | null;
  result?: unknown;
  error?: { code: number; message: string };
}

let sessionId = crypto.randomUUID();

function sseResponse(payload: JsonRpcResponse | JsonRpcResponse[]): Response {
  const body = `event: message\ndata: ${JSON.stringify(payload)}\n\n`;
  return new Response(body, {
    status: 200,
    headers: {
      ...CORS_HEADERS,
      "content-type": "text/event-stream",
      "cache-control": "no-cache",
      "mcp-session-id": sessionId,
    },
  });
}

async function handleRpc(req: JsonRpcRequest): Promise<JsonRpcResponse | null> {
  const id = req.id ?? null;
  const method = req.method ?? "";
  const params = req.params ?? {};

  // Notifications (no id) get no response body.
  const isNotification = req.id === undefined || req.id === null;

  switch (method) {
    case "initialize": {
      sessionId = crypto.randomUUID();
      const requested = typeof params.protocolVersion === "string" ? params.protocolVersion : PROTOCOL_VERSION;
      return jsonRpcResult(id, {
        protocolVersion: requested,
        capabilities: { tools: { listChanged: false }, resources: {} },
        serverInfo: { name: SERVER_NAME, version: SERVER_VERSION },
      });
    }
    case "notifications/initialized":
    case "notifications/cancelled":
    case "notifications/progress":
    case "notifications/roots/list_changed":
      return null;
    case "ping":
      return jsonRpcResult(id, {});
    case "tools/list":
      return jsonRpcResult(id, { tools: TOOLS });
    case "tools/call": {
      const name = typeof params.name === "string" ? params.name : "";
      const args = (params.arguments as Record<string, unknown>) ?? {};
      try {
        const result = await callTool(name, args);
        const text = typeof result === "string" ? result : JSON.stringify(result, null, 2);
        return jsonRpcResult(id, { content: [{ type: "text", text }], isError: false });
      } catch (err) {
        const message = err instanceof Error ? err.message : String(err);
        return jsonRpcResult(id, { content: [{ type: "text", text: `Error: ${message}` }], isError: true });
      }
    }
    case "resources/list":
      return jsonRpcResult(id, { resources: [] });
    case "resources/templates/list":
      return jsonRpcResult(id, { resourceTemplates: [] });
    case "prompts/list":
      return jsonRpcResult(id, { prompts: [] });
    case "completion/complete":
      return jsonRpcResult(id, { completion: { values: [], total: 0, hasMore: false } });
    default:
      if (isNotification) return null;
      return jsonRpcError(id, -32601, `Method not found: ${method}`);
  }
}

async function handleMcpPost(request: Request): Promise<Response> {
  let payload: JsonRpcRequest | JsonRpcRequest[];
  try {
    payload = await request.json();
  } catch {
    return sseResponse(jsonRpcError(null, -32700, "Parse error: Invalid JSON"));
  }

  const batch = Array.isArray(payload) ? payload : [payload];
  const responses: JsonRpcResponse[] = [];

  for (const req of batch) {
    const res = await handleRpc(req ?? {});
    if (res) responses.push(res);
  }

  if (responses.length === 0) {
    // Only notifications were received.
    return new Response(null, { status: 202, headers: { ...CORS_HEADERS, "mcp-session-id": sessionId } });
  }

  const out = Array.isArray(payload) ? responses : responses[0];
  return sseResponse(out);
}

// ------------------------------------------------------------------ serve ---

export async function handler(request: Request): Promise<Response> {
  const url = new URL(request.url);
  const method = request.method.toUpperCase();

  if (method === "OPTIONS") {
    return new Response(null, { status: 204, headers: CORS_HEADERS });
  }

  const path = url.pathname;
  const isMcpPath = path.endsWith("/mcp");

  if (method === "GET") {
    if (isMcpPath) {
      // Streamable HTTP: server-initiated stream not offered in stateless mode.
      return new Response(JSON.stringify({ error: "Method Not Allowed" }), {
        status: 405,
        headers: { ...CORS_HEADERS, "content-type": "application/json", allow: "POST, OPTIONS" },
      });
    }
    return new Response(
      JSON.stringify({
        name: SERVER_NAME,
        version: SERVER_VERSION,
        protocol: "mcp",
        transport: "streamable-http",
      }),
      { status: 200, headers: { ...CORS_HEADERS, "content-type": "application/json" } },
    );
  }

  if (method === "DELETE") {
    return new Response(null, { status: 200, headers: { ...CORS_HEADERS, "mcp-session-id": sessionId } });
  }

  if (method !== "POST") {
    return new Response(JSON.stringify({ error: "Method Not Allowed" }), {
      status: 405,
      headers: { ...CORS_HEADERS, "content-type": "application/json" },
    });
  }

  return handleMcpPost(request);
}

Deno.serve(handler);
