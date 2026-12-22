# goodnotesmcp

An MCP (Model Context Protocol) server that lets AI assistants open and edit
GoodNotes documents (`.goodnotes` files).

## Features

- Lists all GoodNotes documents in a folder.
- Opens a document and returns its structure (pages, items, outline).
- Reads the content of a single page (text boxes, ink strokes, shapes, ...).
- Creates new GoodNotes documents.
- Adds pages, text boxes and ink strokes to existing documents.
- Saves edited documents.
- Recognizes handwriting (ink strokes or images) as text with a pretrained model.
- Adds text boxes with handwriting fonts.

## How it works

The server uses the reverse-engineered GoodNotes document format
([goodnotes-codec](https://github.com/Taylor-Nilsen/goodnotes-codec)) to read and
write `.goodnotes` files (ZIP container with protobuf based event logs and ink).

## Tools

- `list_notebooks` - scan a folder for GoodNotes documents.
- `open_notebook` - open a document and return its structure.
- `read_page` - read a single page.
- `create_notebook` - create a new document.
- `add_page` - add a page.
- `add_text` - add a text box.
- `add_stroke` - add an ink stroke.
- `recognize_handwriting` - recognize handwriting as text.
- `save_notebook` - save after edits.
- `share_file` - host a file under an unguessable UUID link that expires after 30 minutes.

## Setup

```bash
python -m pip install -e .
python server.py
```

Optional for handwriting recognition (downloads the model on first use):

```bash
python -m pip install -e .[handwriting]
```

Set the environment variable `GOODNOTES_DIR` to the folder that contains your
GoodNotes documents.

## Client configuration

### Local (stdio)

Claude Desktop / Claude Code / Cursor / VS Code: add the server with stdio transport:

```json
{
  "mcpServers": {
    "goodnotesmcp": {
      "command": "python",
      "args": ["server.py"]
    }
  }
}
```

### Plugin packaging

The repo also doubles as a plugin archive for agent harnesses:

- `.mcp.json` - MCP server definition (stdio, runs `server.py`).
- `.claude-plugin/plugin.json` - Claude Code / claude.ai plugin manifest.
- `.codex-plugin/plugin.json` - Codex plugin manifest.
- `.agent-plugin/plugin.json` - generic agent plugin manifest.

Install the Python dependencies first (`python -m pip install -e .`); the MCP
entry then starts the local server with `python server.py`.

### Online (Streamable HTTP / MCP API)

Run the server over **MCP Streamable HTTP** on `/mcp` (CORS enabled, stateless):

```bash
# from source
MCP_TRANSPORT=streamable-http MCP_HOST=0.0.0.0 MCP_PORT=8000 python server.py
# or with Docker
docker build -t goodnotesmcp .
docker run -p 8000:8000 goodnotesmcp
```

Then point Claude at `http://localhost:8000/mcp` (remote MCP / "Custom Connector"):

```json
{
  "mcpServers": {
    "goodnotesmcp": { "url": "http://localhost:8000/mcp" }
  }
}
```

Environment: `MCP_HOST`, `MCP_PORT`, `MCP_PATH` (default `/mcp`), `MCP_STATELESS`
(default `1`), `MCP_JSON_RESPONSE`, `MCP_ALLOWED_HOSTS`, `MCP_ALLOWED_ORIGINS`,
`MCP_PUBLIC_URL`, `MCP_SHARE_DIR`, `MCP_SHARE_TTL_SECONDS` (default `1800`),
`GOODNOTES_DIR`, `GOODNOTES_OUTPUT_DIR`.

`share_file` copies a file into `MCP_SHARE_DIR` and returns
`<MCP_PUBLIC_URL>/files/<uuid>`; the link is valid for `MCP_SHARE_TTL_SECONDS`
and the hosted copy is deleted when it expires.

When the server runs behind a reverse proxy or tunnel, set `MCP_ALLOWED_HOSTS`
(comma separated, e.g. `goodnotes.example.org`) and `MCP_ALLOWED_ORIGINS` so the
MCP SDK's DNS-rebinding protection accepts the forwarded Host/Origin headers.

## Online MCP API (hosted)

A stateless online version is deployed as a Supabase Edge Function and speaks
MCP Streamable HTTP, ready to add as a remote connector in Claude:

```
https://vgnsuywvoqkzqhxipvct.supabase.co/functions/v1/goodnotes-mcp/mcp
```

```json
{
  "mcpServers": {
    "goodnotesmcp": { "url": "https://vgnsuywvoqkzqhxipvct.supabase.co/functions/v1/goodnotes-mcp/mcp" }
  }
}
```

Claude Desktop: *Settings → Connectors → Add custom connector* with the URL above.

**Online tools** (stateless, no local filesystem, nothing persisted):

- `ping` - health check; returns `pong`.
- `create_markdown_text_document` - `rawMarkdown` + `title`, returns normalized markdown.

### Online `.goodnotes` editing

Full `.goodnotes` document tools (base64 documents in/out) are implemented by
`goodnotes-mcp-pyodide`, which runs the pure-Python `goodnotes` codec inside
[Pyodide](https://pyodide.org) (Python/WASM). It works on **local Deno /
self-hosted Deno**:

```bash
deno run --allow-all supabase/functions/goodnotes-mcp-pyodide/index.ts
# PYTHON sources are fetched from this repo; override with GOODNOTES_PY_BASE_URL
```

Online `.goodnotes` tools in that variant: `create_notebook`, `open_notebook`,
`read_page`, `add_page`, `add_text`, `add_stroke`, `save_notebook`.

Note: on the **Supabase hosted edge runtime**, Pyodide cannot currently
initialize its `_pyodide._importhook` stdlib hook, so `.goodnotes` editing is
not served there; use the pure-Deno `goodnotes-mcp` above for a hosted MCP API
and the self-hosted Python server (below) for full `.goodnotes` editing.

### Redeploying the online API

```bash
npx supabase functions deploy goodnotes-mcp --no-verify-jwt
```

Source: `supabase/functions/goodnotes-mcp/`.
