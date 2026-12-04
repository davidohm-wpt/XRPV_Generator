"""CW Updates page (Admin section, Developers only).

The CW Calibration (CWCR) and CW Commissioning (CWCQ) forms are developed in two claude.ai
chats. Pulling a new version is done by Claude (Claude app -> Scheduled -> the task ->
Run now): it opens Chrome minimized, downloads the files, merges, tests and pushes.
This page shows what the program has now, when each form was last checked/pulled (on the
PC that runs the update), and how to start an update.
"""
import json
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse

import auth

BASE_DIR = Path(__file__).resolve().parent
PAGE = BASE_DIR / "admin_cw.html"
router = APIRouter()

FORMS = [
    {"key": "cwcr", "title": "CW Calibration", "code": "CWCR", "page": "/cwcr.html",
     "chat": "https://claude.ai/chat/983a80f5-3c0c-452d-836d-1875a684f1df",
     "task": "CW Calibration update (กด Run now)", "state": "_reference/cwcr_sync_state.json"},
    {"key": "cwcq", "title": "CW Commissioning", "code": "CWCQ", "page": "/commissioning.html",
     "chat": "https://claude.ai/chat/970d32cc-0bbb-4420-a94c-b817ff979439",
     "task": "CW Commissioning update (กด Run now)", "state": "_reference/cwcq_sync_state.json"},
]


def _developer(request: Request):
    me = auth.current_user(request)
    if not me:
        raise HTTPException(status_code=401, detail="Please sign in again.")
    if me["role"] != "developer":
        raise HTTPException(status_code=403, detail="Developers only.")
    return me


def _version(key: str) -> str:
    try:
        if key == "cwcr":
            m = re.search(r'CWCR_VERSION\s*=\s*"([^"]+)"', (BASE_DIR / "cwcr.py").read_text(encoding="utf-8"))
            return "v" + m.group(1) if m else ""
        m = re.search(r"Ver\.\s*([0-9][0-9.]*)", (BASE_DIR / "commissioning.html").read_text(encoding="utf-8")[:2000])
        return "Ver. " + m.group(1) if m else ""
    except Exception:
        return ""


def _state(rel: str) -> dict:
    try:
        return json.loads((BASE_DIR / rel).read_text(encoding="utf-8-sig"))
    except Exception:
        return {}


@router.get("/admin/cw")
def page(request: Request):
    me = auth.current_user(request)
    if not me or me["role"] != "developer":
        return RedirectResponse("/", status_code=303)
    return FileResponse(PAGE, headers={"Cache-Control": "no-store"})


@router.get("/api/admin/cw")
def info(request: Request):
    _developer(request)
    out = []
    for f in FORMS:
        st = _state(f["state"])
        out.append({k: f[k] for k in ("key", "title", "code", "page", "chat", "task")} | {
            "version": _version(f["key"]),
            "synced": st.get("last_version_label", ""),
            "pulled_at": st.get("last_pulled_at", ""),
            "checked_at": st.get("last_checked_at", ""),
            "commit": st.get("last_commit", ""),
            "has_state": bool(st),
        })
    return {"forms": out}
