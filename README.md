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
(default `1`), `MCP_JSON_RESPONSE`, `GOODNOTES_DIR`, `GOODNOTES_OUTPUT_DIR`.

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

**Online tools** (no local filesystem; documents travel as base64):

- `create_notebook` - create a `.goodnotes` document, returns `document_base64`.
- `open_notebook` - open a base64 document and return its structure.
- `read_page` - read a single page of a base64 document.
- `add_page` - add a page, returns updated `document_base64`.
- `add_text` - add a text box, returns updated `document_base64`.
- `add_stroke` - add an ink stroke, returns updated `document_base64`.
- `save_notebook` - re-serialize + validate, returns clean `document_base64`.

Pass a returned `document_base64` back in to chain edits. Nothing is persisted
server-side. Handwriting recognition and local folder scanning remain
local-only (see above).

### Redeploying the online API

```bash
node scripts/gen_py_bundle.mjs   # regenerate embedded Python bundle (optional)
npx supabase functions deploy goodnotes-mcp --no-verify-jwt
```

Source: `supabase/functions/goodnotes-mcp/`. The edge function runs the
pure-Python `goodnotes` codec inside [Pyodide](https://pyodide.org)
(Python/WASM) and fetches it from this repo at cold start; override with
`GOODNOTES_PY_BASE_URL`.
