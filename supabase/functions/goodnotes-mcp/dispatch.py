"""Online (Pyodide/WASM) dispatch for the goodnotesmcp Supabase Edge Function.

Runs inside Python-in-WASM. Documents travel in/out as base64 `.goodnotes`
files; there is no local filesystem access for callers. Mirrors the tool
semantics of the local stdio/HTTP server in server.py.
"""

from __future__ import annotations

import base64
import json
import os
import sys

sys.path.insert(0, "/gnpkg")

from goodnotes.model import (  # noqa: E402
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

PAPER_TEMPLATES = ("blank", "dotted", "squared", "narrow_ruled", "wide_ruled")
PAPER_COLORS = ("white", "yellow", "black")
_TMP = "/tmp"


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


def _text_of(rt) -> str:
    if rt is None:
        return ""
    return getattr(rt, "text", None) or ""


def _page_info(page: Page) -> dict:
    return {
        "page_id": page.page_id,
        "key": page.key,
        "size": list(page.size),
        "template": page.template,
        "background": page.background,
        "items": [_kind_name(i) for i in page.visible()],
    }


def _document_info(doc: Document) -> dict:
    return {
        "title": doc.title,
        "doc_id": doc.doc_id,
        "pages": [_page_info(p) for p in doc.pages],
        "outline": [[t, (p.page_id if p else None)] for t, p in doc.outline],
        "problems": doc.problems(),
    }


def _render_page(doc: Document, page_number: int) -> str:
    if page_number < 1 or page_number > len(doc.pages):
        return f"Page {page_number} out of range. Document has {len(doc.pages)} page(s)."
    page = doc.pages[page_number - 1]
    lines = [
        f"# {doc.title}",
        f"Page {page_number} (`{page.page_id}`, size {page.size[0]:.2f}x{page.size[1]:.2f})",
    ]
    found = False
    for t in page.visible():
        found = True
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


def _read_doc_b64(b64: str) -> str:
    if not b64:
        raise ValueError("document_base64 is required (a .goodnotes file as base64)")
    raw = base64.b64decode(b64)
    path = os.path.join(_TMP, "in.goodnotes")
    with open(path, "wb") as f:
        f.write(raw)
    return path


def _write_doc_b64(doc: Document, name: str) -> str:
    path = os.path.join(_TMP, name)
    doc.save(path)
    with open(path, "rb") as f:
        data = f.read()
    return base64.b64encode(data).decode("ascii")


def dispatch(tool: str, args_json: str) -> str:
    args = json.loads(args_json or "{}")

    if tool == "create_notebook":
        title = args.get("title", "Untitled")
        template = args.get("template", "blank")
        color = args.get("color", "white")
        pages = max(1, int(args.get("pages", 1)))
        doc = Document.new(title=title, template=template, color=color, pages=pages)
        out_b64 = _write_doc_b64(doc, "new.goodnotes")
        info = _document_info(Document(os.path.join(_TMP, "new.goodnotes")))
        return json.dumps({"document_base64": out_b64, "info": info}, default=str)

    if tool == "open_notebook":
        path = _read_doc_b64(args.get("document_base64", ""))
        doc = Document(path)
        return json.dumps(_document_info(doc), default=str, indent=2)

    if tool == "read_page":
        path = _read_doc_b64(args.get("document_base64", ""))
        doc = Document(path)
        return _render_page(doc, int(args.get("page_number", 1)))

    if tool == "add_page":
        path = _read_doc_b64(args.get("document_base64", ""))
        doc = Document(path)
        page = doc.add_page()
        template = args.get("template", "blank")
        color = args.get("color", "white")
        if template:
            doc.set_paper(page, template, color)
        if args.get("title"):
            doc.title = args["title"]
        out_b64 = _write_doc_b64(doc, "out.goodnotes")
        info = _document_info(Document(os.path.join(_TMP, "out.goodnotes")))
        return json.dumps({"document_base64": out_b64, "info": info}, default=str, indent=2)

    if tool == "add_text":
        path = _read_doc_b64(args.get("document_base64", ""))
        doc = Document(path)
        page_number = int(args.get("page_number", 1))
        if page_number < 1 or page_number > len(doc.pages):
            return json.dumps({"error": f"Page {page_number} out of range. Document has {len(doc.pages)} page(s)."})
        page = doc.pages[page_number - 1]
        font_size = float(args.get("font_size", 24.0))
        font = args.get("font", "Helvetica Neue")
        rt = rich_text(args["text"], size=font_size, bold=bool(args.get("bold", False)), font=font)
        item = new_box(
            doc,
            origin=(float(args.get("x", 60.0)), float(args.get("y", 60.0))),
            size=(float(args.get("width", 250.0)), font_size * 2.0),
            text=rt,
            font=font,
            font_size=font_size,
        )
        page.append(item)
        out_b64 = _write_doc_b64(doc, "out.goodnotes")
        info = _document_info(Document(os.path.join(_TMP, "out.goodnotes")))
        return json.dumps({"document_base64": out_b64, "info": info}, default=str, indent=2)

    if tool == "add_stroke":
        path = _read_doc_b64(args.get("document_base64", ""))
        doc = Document(path)
        page_number = int(args.get("page_number", 1))
        if page_number < 1 or page_number > len(doc.pages):
            return json.dumps({"error": f"Page {page_number} out of range. Document has {len(doc.pages)} page(s)."})
        page = doc.pages[page_number - 1]
        color = args.get("color") or [0.0, 0.0, 0.0, 1.0]
        item = new_stroke(
            doc,
            _norm_commands(args.get("commands")),
            color=tuple(color),
            thickness=float(args.get("thickness", 1.5)),
        )
        page.append(item)
        out_b64 = _write_doc_b64(doc, "out.goodnotes")
        info = _document_info(Document(os.path.join(_TMP, "out.goodnotes")))
        return json.dumps({"document_base64": out_b64, "info": info}, default=str, indent=2)

    if tool == "save_notebook":
        path = _read_doc_b64(args.get("document_base64", ""))
        doc = Document(path)
        out_b64 = _write_doc_b64(doc, "out.goodnotes")
        reread = Document(os.path.join(_TMP, "out.goodnotes"))
        return json.dumps(
            {"document_base64": out_b64, "title": reread.title, "problems": reread.problems()},
            default=str,
            indent=2,
        )

    raise ValueError(f"Unknown tool: {tool}")
