// goodnotesmcp — online MCP API (MCP Streamable HTTP, stateless, pure Deno).
// GoodNotes document tools run in the self-hosted Python server; this online
// endpoint exposes a working MCP surface plus create_markdown_text_document.

const SERVER_NAME = "goodnotesmcp";
const SERVER_VERSION = "0.1.0";
const PROTOCOL_VERSION = "2025-03-26";

const CORS_HEADERS: Record<string, string> = {
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET, POST, DELETE, OPTIONS",
  "access-control-allow-headers":
    "content-type, mcp-protocol-version, mcp-session-id, x-session-id, openai-session-id, sessionid, access-control-request-private-network, x-mcp-client, mcp-client, x-mcp-host, mcp-host, x-mcp-app, mcp-app",
  "access-control-expose-headers": "mcp-session-id",
  "vary": "Origin",
};

const TOOLS = [
  {
    name: "create_markdown_text_document",
    title: "Markdown",
    description: "Render markdown content as formatted text. Pass rawMarkdown + title; returns normalized markdown.",
    inputSchema: {
      type: "object",
      properties: {
        rawMarkdown: { type: "string", description: "The raw markdown text. Must not be empty.", minLength: 1 },
        title: { type: "string", description: "A short title of the markdown.", minLength: 1, maxLength: 120 },
      },
      required: ["rawMarkdown", "title"],
      additionalProperties: false,
    },
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
  },
  {
    name: "ping",
    title: "Ping",
    description: "Health check; returns 'pong'.",
    inputSchema: { type: "object", properties: {}, additionalProperties: false },
    annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
  },
];

interface JsonRpcRequest { jsonrpc?: string; id?: string | number | null; method?: string; params?: Record<string, unknown>; }
interface JsonRpcResponse { jsonrpc: string; id: string | number | null; result?: unknown; error?: { code: number; message: string }; }
function jsonRpcResult(id: string | number | null, result: unknown): JsonRpcResponse { return { jsonrpc: "2.0", id, result }; }
function jsonRpcError(id: string | number | null, code: number, message: string): JsonRpcResponse { return { jsonrpc: "2.0", id, error: { code, message } }; }

let sessionId = crypto.randomUUID();

function sseResponse(payload: JsonRpcResponse | JsonRpcResponse[]): Response {
  const body = `event: message\ndata: ${JSON.stringify(payload)}\n\n`;
  return new Response(body, { status: 200, headers: { ...CORS_HEADERS, "content-type": "text/event-stream", "cache-control": "no-cache", "mcp-session-id": sessionId } });
}

async function handleRpc(req: JsonRpcRequest): Promise<JsonRpcResponse | null> {
  const id = req.id ?? null;
  const method = req.method ?? "";
  const params = req.params ?? {};
  const isNotification = req.id === undefined || req.id === null;
  switch (method) {
    case "initialize": {
      sessionId = crypto.randomUUID();
      const requested = typeof params.protocolVersion === "string" ? params.protocolVersion : PROTOCOL_VERSION;
      return jsonRpcResult(id, { protocolVersion: requested, capabilities: { tools: { listChanged: false }, resources: {} }, serverInfo: { name: SERVER_NAME, version: SERVER_VERSION } });
    }
    case "notifications/initialized": case "notifications/cancelled": case "notifications/progress": case "notifications/roots/list_changed": return null;
    case "ping": return jsonRpcResult(id, {});
    case "tools/list": return jsonRpcResult(id, { tools: TOOLS });
    case "tools/call": {
      const name = typeof params.name === "string" ? params.name : "";
      const args = (params.arguments as Record<string, unknown>) ?? {};
      try {
        if (name === "ping") return jsonRpcResult(id, { content: [{ type: "text", text: "pong" }], isError: false });
        if (name === "create_markdown_text_document") {
          const rawMarkdown = String(args.rawMarkdown ?? "");
          const title = String(args.title ?? "");
          if (!rawMarkdown.trim()) return jsonRpcResult(id, { content: [{ type: "text", text: "rawMarkdown must not be empty" }], isError: true });
          const text = `# ${title}\n\n${rawMarkdown}`;
          return jsonRpcResult(id, { content: [{ type: "text", text }], isError: false });
        }
        return jsonRpcResult(id, { content: [{ type: "text", text: `Unknown tool: ${name}` }], isError: true });
      } catch (err) {
        const message = err instanceof Error ? err.message : String(err);
        return jsonRpcResult(id, { content: [{ type: "text", text: `Error: ${message}` }], isError: true });
      }
    }
    case "resources/list": return jsonRpcResult(id, { resources: [] });
    case "resources/templates/list": return jsonRpcResult(id, { resourceTemplates: [] });
    case "prompts/list": return jsonRpcResult(id, { prompts: [] });
    case "completion/complete": return jsonRpcResult(id, { completion: { values: [], total: 0, hasMore: false } });
    default: if (isNotification) return null; return jsonRpcError(id, -32601, `Method not found: ${method}`);
  }
}

async function handleMcpPost(request: Request): Promise<Response> {
  let payload: JsonRpcRequest | JsonRpcRequest[];
  try { payload = await request.json(); } catch { return sseResponse(jsonRpcError(null, -32700, "Parse error: Invalid JSON")); }
  const batch = Array.isArray(payload) ? payload : [payload];
  const responses: JsonRpcResponse[] = [];
  for (const req of batch) { const res = await handleRpc(req ?? {}); if (res) responses.push(res); }
  if (responses.length === 0) return new Response(null, { status: 202, headers: { ...CORS_HEADERS, "mcp-session-id": sessionId } });
  return sseResponse(Array.isArray(payload) ? responses : responses[0]);
}

export async function handler(request: Request): Promise<Response> {
  const url = new URL(request.url);
  const method = request.method.toUpperCase();
  if (method === "OPTIONS") return new Response(null, { status: 204, headers: CORS_HEADERS });
  const isMcpPath = url.pathname.endsWith("/mcp");
  if (method === "GET") {
    if (isMcpPath) return new Response(JSON.stringify({ error: "Method Not Allowed" }), { status: 405, headers: { ...CORS_HEADERS, "content-type": "application/json", allow: "POST, OPTIONS" } });
    return new Response(JSON.stringify({ name: SERVER_NAME, version: SERVER_VERSION, protocol: "mcp", transport: "streamable-http" }), { status: 200, headers: { ...CORS_HEADERS, "content-type": "application/json" } });
  }
  if (method === "DELETE") return new Response(null, { status: 200, headers: { ...CORS_HEADERS, "mcp-session-id": sessionId } });
  if (method !== "POST") return new Response(JSON.stringify({ error: "Method Not Allowed" }), { status: 405, headers: { ...CORS_HEADERS, "content-type": "application/json" } });
  return handleMcpPost(request);
}

Deno.serve(handler);
