"""goodnotesmcp - an MCP server that opens and edits GoodNotes documents."""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from goodnotes.handwriting import (
    handwriting_model_id,
    image_bytes_from_base64,
    image_to_text,
    strokes_to_image,
)
from goodnotes.model import (
    Box,
    Document,
    Image,
    Line,
    Math,
    Page,
    RichText,
    Sticky,
    Stroke,
    new_box,
    new_stroke,
    rich_text,
)

mcp = FastMCP("goodnotes")

DEFAULT_SCAN_DIR = Path(
    os.environ.get("GOODNOTES_DIR", str(Path.home() / "Documents" / "Goodnotes"))
)
OUTPUT_DIR = Path(
    os.environ.get(
        "GOODNOTES_OUTPUT_DIR", str(Path(__file__).resolve().parent / "created_notebooks")
    )
)

PAPER_TEMPLATES = ("blank", "dotted", "squared", "narrow_ruled", "wide_ruled")
PAPER_COLORS = ("white", "yellow", "black")

SHARE_TTL_SECONDS = int(os.environ.get("MCP_SHARE_TTL_SECONDS", "1800"))
SHARE_DIR = Path(
    os.environ.get("MCP_SHARE_DIR", str(Path(__file__).resolve().parent / "shared"))
)
PUBLIC_BASE_URL = os.environ.get("MCP_PUBLIC_URL", "").rstrip("/")

_SHARES: dict[str, dict] = {}
_SHARES_LOCK = threading.Lock()


def _public_base_url() -> str:
    if PUBLIC_BASE_URL:
        return PUBLIC_BASE_URL
    host = os.environ.get("MCP_HOST", "localhost")
    if host in ("0.0.0.0", "::"):
        host = "localhost"
    return f"http://{host}:{os.environ.get('MCP_PORT', '8000')}"


def _delete_share(file_id: str) -> None:
    with _SHARES_LOCK:
        item = _SHARES.pop(file_id, None)
    if item is not None:
        try:
            item["path"].unlink(missing_ok=True)
        except OSError:
            pass


def _cleanup_shares() -> None:
    now = time.time()
    with _SHARES_LOCK:
        expired = [fid for fid, item in _SHARES.items() if item["expires_at"] <= now]
    for file_id in expired:
        _delete_share(file_id)


def _cleanup_share_dir() -> None:
    """Remove leftover shared files from earlier runs that outlived their TTL."""
    if not SHARE_DIR.is_dir():
        return
    cutoff = time.time() - SHARE_TTL_SECONDS
    for path in SHARE_DIR.iterdir():
        try:
            if path.is_file() and path.stat().st_mtime < cutoff:
                path.unlink()
        except OSError:
            pass


def _kind_name(t) -> str:
    if isinstance(t, Stroke):
        return "stroke"
    if isinstance(t, Box):
        return "box"
    if isinstance(t, Sticky):
        return "sticky"
    if isinstance(t, Line):
        return "line"
    if isinstance(t, Image):
        return "image"
    if isinstance(t, Math):
        return "math"
    return type(t).__name__


def _is_goodnotes_file(path: Path) -> bool:
    name = path.name.lower()
    return name.endswith((".goodnotes", ".goodnotes.zip"))


def _find_notebooks(directory: str | None) -> list:
    root = Path(directory) if directory else DEFAULT_SCAN_DIR
    if not root.is_dir():
        raise FileNotFoundError(f"GoodNotes folder not found: {root}")
    return sorted(p for p in root.rglob("*") if p.is_file() and _is_goodnotes_file(p))


def _page_info(page: Page) -> dict:
    kinds = []
    for item in page.visible():
        kinds.append(_kind_name(item))
    return {
        "page_id": page.page_id,
        "key": page.key,
        "size": list(page.size),
        "template": page.template,
        "background": page.background,
        "items": kinds,
    }


def _document_info(path: str) -> dict:
    doc = Document(path)
    return {
        "path": str(path),
        "title": doc.title,
        "doc_id": doc.doc_id,
        "pages": [_page_info(p) for p in doc.pages],
        "outline": [[t, (p.page_id if p else None)] for t, p in doc.outline],
        "problems": doc.problems(),
    }


def _norm_commands(raw) -> list:
    out = []
    for cmd in raw or []:
        kind = str(cmd[0]).upper()
        nums = [float(v) for v in list(cmd[1:])]
        if kind == "M":
            if len(nums) < 2:
                raise ValueError("Move command needs x and y")
            out.append(("M", (nums[0], nums[1])))
        elif kind == "L":
            if len(nums) < 2:
                raise ValueError("Line command needs x and y")
            out.append(("L", (nums[0], nums[1])))
        elif kind == "Q":
            if len(nums) < 4:
                raise ValueError("Quad needs control x, control y, end x, end y")
            out.append(("Q", (nums[0], nums[1]), (nums[2], nums[3])))
        else:
            raise ValueError(f"Unknown stroke command: {kind}")
    if not out:
        raise ValueError("commands must not be empty")
    return out


def _text_of(rt: RichText | None) -> str:
    if rt is None:
        return ""
    return rt.text or ""


@mcp.tool()
def list_notebooks(directory: str | None = None) -> str:
    """List all GoodNotes documents found in a folder.

    Args:
        directory: Root folder to scan. Defaults to the GoodNotes documents folder.
    """
    paths = _find_notebooks(directory)
    results = []
    for p in paths:
        try:
            info = _document_info(str(p))
        except Exception:  # noqa: BLE001
            results.append(f"- **{p.name}**: ERROR could not open document")
            continue
        pages = info["pages"]
        page_desc = ", ".join(
            f"{i + 1}. `{pg['page_id']}` ({pg['size'][0]:.0f}x{pg['size'][1]:.0f}pt, items: {','.join(pg['items']) or 'none'})"
            for i, pg in enumerate(pages)
        )
        results.append(
            f"- **{info['title']}** (`{info['doc_id']}`): {len(pages)} page(s)\n  {page_desc}"
        )
    if not results:
        return f"No GoodNotes documents found in {directory or DEFAULT_SCAN_DIR}"
    return "\n".join(results)


@mcp.tool()
def open_notebook(path: str) -> str:
    """Open a GoodNotes document and return its structure.

    Args:
        path: Full path to the .goodnotes file.
    """
    return json.dumps(_document_info(path), default=str, indent=2)


@mcp.tool()
def read_page(path: str, page_number: int) -> str:
    """Read the content of a single page of a GoodNotes document.

    Args:
        path: Full path to the .goodnotes file.
        page_number: 1-based page number.
    """
    doc = Document(path)
    if page_number < 1 or page_number > len(doc.pages):
        return f"Page {page_number} out of range. Document has {len(doc.pages)} page(s)."
    page = doc.pages[page_number - 1]
    lines = [f"# {doc.title}", f"Page {page_number} (`{page.page_id}`, size {page.size[0]:.2f}x{page.size[1]:.2f})"]
    found = False
    for item in page.visible():
        found = True
        t = item
        if isinstance(t, Box):
            lines.append(f"- [box] text={_text_of(t.text)!r} origin={t.origin} size={t.size} fill={t.fill}")
        elif isinstance(t, Sticky):
            lines.append(f"- [sticky] text={_text_of(t.text)!r} color={t.color} origin={t.origin} size={t.size}")
        elif isinstance(t, Math):
            lines.append(f"- [math] latex={t.latex}")
        elif isinstance(t, Line):
            lines.append(f"- [line] points={t.points} arrow={t.arrow}")
        elif isinstance(t, Image):
            lines.append(f"- [image] attachment={t.attachment}")
        elif isinstance(t, Stroke):
            lines.append(f"- [stroke] pen={t.pen} color={t.color} thickness={t.thickness} commands={len(t.commands or [])}")
    if not found:
        lines.append("- (empty page)")
    return "\n".join(lines)


@mcp.tool()
def create_notebook(
    title: str,
    template: str = "blank",
    color: str = "white",
    pages: int = 1,
    path: str | None = None,
) -> str:
    """Create a new GoodNotes document.

    Args:
        title: Title of the notebook.
        template: Paper template (blank, dotted, squared, narrow_ruled, wide_ruled).
        color: Paper color (white, yellow, black).
        pages: Number of pages to create.
        path: Optional file path to write the document to. Defaults to a generated file in the output folder.
    """
    doc = Document.new(title=title, template=template, color=color, pages=max(1, pages))
    target = Path(path) if path else OUTPUT_DIR / f"{re.sub(r'[^a-zA-Z0-9_-]+', '_', title).strip('_')}.goodnotes"
    if not path:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    doc.save(str(target))
    return json.dumps(_document_info(str(target)), default=str, indent=2)


@mcp.tool()
def add_page(path: str, title: str | None = None, template: str = "blank", color: str = "white") -> str:
    """Add a new page to a GoodNotes document and save it.

    Args:
        path: Full path to the .goodnotes file.
        title: Optional title for the new page.
        template: Paper template (blank, dotted, squared, narrow_ruled, wide_ruled).
        color: Paper color (white, yellow, black).
    """
    doc = Document(path)
    page = doc.add_page()
    if template:
        doc.set_paper(page, template, color)
    if title:
        doc.title = title
    doc.save(path)
    return json.dumps(_document_info(path), default=str, indent=2)


@mcp.tool()
def add_text(
    path: str,
    page_number: int,
    text: str,
    x: float = 60.0,
    y: float = 60.0,
    width: float = 250.0,
    font_size: float = 24.0,
    bold: bool = False,
    font: str = "Helvetica Neue",
) -> str:
    """Add a text box with the given text to a page of a GoodNotes document and save it.

    Args:
        path: Full path to the .goodnotes file.
        page_number: 1-based page number.
        text: Text to write.
        x: Origin x in page units.
        y: Origin y in page units.
        width: Box width in page units.
        font_size: Font size in points.
        bold: Whether the text is bold.
        font: Font name for the text (e.g. Helvetica Neue, Caveat for handwriting).
    """
    doc = Document(path)
    if page_number < 1 or page_number > len(doc.pages):
        return f"Page {page_number} out of range. Document has {len(doc.pages)} page(s)."
    page = doc.pages[page_number - 1]
    rt = rich_text(text, size=font_size, bold=bold, font=font)
    item = new_box(doc, origin=(x, y), size=(width, font_size * 2.0), text=rt, font=font, font_size=font_size)
    page.append(item)
    doc.save(path)
    return json.dumps(_document_info(path), default=str, indent=2)


@mcp.tool()
def add_stroke(
    path: str,
    page_number: int,
    commands: list,
    color: list | None = None,
    thickness: float = 1.5,
) -> str:
    """Add an ink stroke to a page of a GoodNotes document and save it.

    Args:
        path: Full path to the .goodnotes file.
        page_number: 1-based page number.
        commands: Stroke commands, e.g. [["M", 60, 100], ["L", 200, 50], ["Q", 100, 80, 150, 120]].
        color: RGBA color as list of four floats (0..1).
        thickness: Stroke thickness in page units.
    """
    if color is None:
        color = [0.0, 0.0, 0.0, 1.0]
    doc = Document(path)
    if page_number < 1 or page_number > len(doc.pages):
        return f"Page {page_number} out of range. Document has {len(doc.pages)} page(s)."
    page = doc.pages[page_number - 1]
    item = new_stroke(doc, _norm_commands(commands), color=tuple(color), thickness=thickness)
    page.append(item)
    doc.save(path)
    return json.dumps(_document_info(path), default=str, indent=2)


@mcp.tool()
def recognize_handwriting(
    path: str | None = None,
    page_number: int | None = None,
    commands: list | None = None,
    image: str | None = None,
) -> str:
    """Recognize handwriting (ink strokes or image) as text with a pretrained handwriting model.

    Args:
        path: Full path to the .goodnotes file. Required unless `commands` or `image` are given.
        page_number: 1-based page number. Required when `path` is given.
        commands: Stroke commands of the handwriting, e.g. [["M", 60, 100], ["L", 200, 50], ["Q", 100, 80, 150, 120]].
        image: Base64 image (PNG/JPEG) or data URI of the handwriting to recognize.
    """
    if image:
        text = image_to_text(image_bytes_from_base64(image))
        source = "image"
    elif commands:
        normalized = _norm_commands(commands)
        text = image_to_text(strokes_to_image(normalized))
        source = "commands"
    elif path and page_number is not None:
        doc = Document(path)
        if page_number < 1 or page_number > len(doc.pages):
            return f"Page {page_number} out of range. Document has {len(doc.pages)} page(s)."
        page = doc.pages[page_number - 1]
        strokes = [i for i in page.visible() if isinstance(i, Stroke)]
        text = image_to_text(strokes_to_image(strokes))
        source = f"page {page_number}"
    else:
        raise ValueError("recognize_handwriting needs `image`, `commands` or `path` + `page_number`")
    return json.dumps({"source": source, "text": text, "model": handwriting_model_id()}, default=str)


@mcp.tool()
def save_notebook(path: str) -> str:
    """Save a GoodNotes document after edits.

    Args:
        path: Full path to the .goodnotes file.
    """
    doc = Document(path)
    doc.save(path)
    return json.dumps({"path": path, "title": doc.title, "problems": doc.problems()}, default=str, indent=2)


@mcp.tool()
def share_file(path: str) -> str:
    """Host a file under an unguessable UUID link that expires after 30 minutes.

    The file is copied to the share directory and served at
    `<public-url>/files/<uuid>`; it is deleted automatically when the link expires.

    Args:
        path: Full path to the file to share (e.g. a .goodnotes document).
    """
    src = Path(path).expanduser()
    if not src.is_file():
        raise FileNotFoundError(f"File not found: {src}")
    _cleanup_shares()
    SHARE_DIR.mkdir(parents=True, exist_ok=True)
    file_id = uuid.uuid4().hex
    dest = SHARE_DIR / f"{file_id}{src.suffix}"
    shutil.copy2(src, dest)
    expires_at = time.time() + SHARE_TTL_SECONDS
    with _SHARES_LOCK:
        _SHARES[file_id] = {"path": dest, "expires_at": expires_at, "name": src.name}
    timer = threading.Timer(SHARE_TTL_SECONDS, _delete_share, args=(file_id,))
    timer.daemon = True
    timer.start()
    return json.dumps(
        {
            "url": f"{_public_base_url()}/files/{file_id}",
            "file_id": file_id,
            "name": src.name,
            "expires_at": datetime.fromtimestamp(expires_at, tz=timezone.utc).isoformat(),
            "expires_in_seconds": SHARE_TTL_SECONDS,
        },
        indent=2,
    )


def _run_http() -> None:
    """Serve the MCP server over Streamable HTTP (/mcp) with CORS enabled."""
    import uvicorn
    from starlette.middleware.cors import CORSMiddleware
    from starlette.responses import FileResponse, JSONResponse

    host = os.environ.get("MCP_HOST", "0.0.0.0")
    port = int(os.environ.get("MCP_PORT", "8000"))
    mcp.settings.host = host
    mcp.settings.port = port
    mcp.settings.streamable_http_path = os.environ.get("MCP_PATH", "/mcp")
    mcp.settings.stateless_http = os.environ.get("MCP_STATELESS", "1").strip().lower() not in ("0", "false", "no")
    mcp.settings.json_response = os.environ.get("MCP_JSON_RESPONSE", "0").strip().lower() in ("1", "true", "yes")

    extra_hosts = [h.strip() for h in os.environ.get("MCP_ALLOWED_HOSTS", "").split(",") if h.strip()]
    extra_origins = [o.strip() for o in os.environ.get("MCP_ALLOWED_ORIGINS", "").split(",") if o.strip()]
    if extra_hosts or extra_origins:
        from mcp.server.transport_security import TransportSecuritySettings

        mcp.settings.transport_security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*", *extra_hosts],
            allowed_origins=["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*", *extra_origins],
        )

    app = mcp.streamable_http_app()

    async def serve_shared_file(request):
        file_id = request.path_params["file_id"]
        _cleanup_shares()
        with _SHARES_LOCK:
            item = dict(_SHARES.get(file_id) or {})
        path = item.get("path")
        if path is None or not Path(path).is_file():
            return JSONResponse({"error": "not found or expired"}, status_code=404)
        return FileResponse(
            path,
            media_type="application/octet-stream",
            filename=item.get("name") or Path(path).name,
        )

    _cleanup_share_dir()
    app.add_route("/files/{file_id}", serve_shared_file, methods=["GET", "HEAD"])

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["mcp-session-id"],
    )
    uvicorn.run(app, host=host, port=port, log_level=os.environ.get("MCP_LOG_LEVEL", "info"))


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(prog="goodnotesmcp")
    parser.add_argument(
        "--transport",
        default=os.environ.get("MCP_TRANSPORT", "stdio"),
        choices=["stdio", "streamable-http"],
        help="MCP transport (default: stdio, or $MCP_TRANSPORT).",
    )
    args, _ = parser.parse_known_args()

    if args.transport == "streamable-http":
        _run_http()
    else:
        mcp.run()


if __name__ == "__main__":
    main()
