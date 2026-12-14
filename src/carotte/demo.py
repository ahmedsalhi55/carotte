"""`carotte demo`: a read-only snapshot of the app's data for a public demo (no backend, no scans).

Writes JSON files that mirror the API responses into `web/public/demo/`, plus the export zip
and the cached geology tiles (CC-BY 4.0). Page images are never included (ADR-006): in demo
mode the app shows the printed text and links to the official page on EXAMINE.
"""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from carotte.config import Settings


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")


def _answers_from_eval(results: Path) -> dict[str, Any]:
    """Precomputed Q&A answers from the last `carotte qa-eval` run, keyed by question."""
    if not results.exists():
        return {}
    data = json.loads(results.read_text(encoding="utf-8"))
    out: dict[str, Any] = {}
    for q in data.get("questions", []):
        if "answer" not in q:
            continue
        cites = []
        for c in q.get("citations", []):
            doc, _, page = c.rpartition(" p")
            cites.append({"doc_id": doc, "page": int(page), "snippet": ""})
        out[q["question"]] = {
            "question": q["question"], "language": q["lang"], "mode": q["mode"], "answer": q["answer"],
            "citations": cites, "sql": q.get("sql"), "columns": [], "rows": [],
            "retrieval": data.get("retrieval_method", ""), "backend": data.get("answer_backend", ""),
            "note": "Precomputed answer (public demo). Live questions run on a local installation.",
        }  # fmt: skip
    return out


def build_demo(s: Settings, out: Path) -> dict[str, int]:
    from carotte.api import app as api

    api.settings = lambda: s
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    counts = {"holes": 0, "tiles": 0}
    with TestClient(api.app) as c:
        for path, name in (
            ("/api/meta", "meta.json"), ("/api/summary", "summary.json"), ("/api/holes", "holes.json"),
            ("/api/map/sigeom", "sigeom.json"), ("/api/documents", "documents.json"),
            ("/api/operations", "operations.json"), ("/api/evaluation", "evaluation.json"),
            ("/api/review/queue", "queue.json"), ("/api/ask/examples", "ask_examples.json"),
        ):  # fmt: skip
            r = c.get(path)
            r.raise_for_status()
            _write(out / name, r.json())
        holes = json.loads((out / "holes.json").read_text(encoding="utf-8"))
        for h in holes:
            r = c.get(f"/api/holes/{h['hole_uid']}")
            r.raise_for_status()
            _write(out / "holes" / f"{h['hole_uid']}.json", r.json())
            counts["holes"] += 1
        export = c.post("/api/export?include=all")
        export.raise_for_status()
        (out / "carotte_export.zip").write_bytes(export.content)
    _write(out / "ask.json", _answers_from_eval(Path("eval/qa_results.json")))
    tiles = s.data_dir / "cache" / "wms_geology"
    if tiles.exists():
        shutil.copytree(tiles, out / "tiles")
        counts["tiles"] = sum(1 for _ in (out / "tiles").rglob("*.png"))
    with zipfile.ZipFile(out / "carotte_export.zip") as z:
        counts["export_files"] = len(z.namelist())
    return counts
