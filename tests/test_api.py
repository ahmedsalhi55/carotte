"""HTTP API on a temporary store (no network, no model)."""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from carotte.api import app as api
from carotte.config import Settings
from carotte.stages.normalize import normalize_document
from carotte.store import connect
from tests.test_normalize_stage import assay, header, lith, page


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    data = tmp_path / "data"
    pdf_path = tmp_path / "GM1.pdf"
    doc = pymupdf.open()
    pg = doc.new_page(width=612, height=792)
    pg.insert_text((72, 100), "0.0 -- 45.0 --- Casing.")
    doc.save(str(pdf_path))
    with connect(data) as con:
        con.execute(
            "insert into documents (doc_id, url, local_path, pages, status) values ('GM 1', 'u', ?, 1, 'ok')",
            [str(pdf_path)],
        )
        payload = page(
            [header("S-2-9")],
            unit="ft",
            lithology=[lith("0.0", "45.0", desc="Casing."), lith("40.0", "60.0", desc="tuff")],
            assays=[assay("45.0", "46.3", "0.24", "Oz/ton")],
        )
        con.execute(
            "insert into extractions values ('GM 1', 1, 'claude_cli', 'haiku', 'v', 'k', 'ok', ?, null, "
            "false, current_timestamp)",
            [json.dumps(payload)],
        )
        normalize_document(con, "GM 1")
        from carotte.stages.validate import validate_document

        validate_document(con, "GM 1")
    monkeypatch.setattr(api, "settings", lambda: Settings(data_dir=data, _env_file=None))  # type: ignore[call-arg]
    with TestClient(api.app) as c:
        yield c


def test_health_and_meta(client: TestClient) -> None:
    assert client.get("/api/health").json()["ok"] is True
    meta = client.get("/api/meta").json()
    assert "CC-BY 4.0" in meta["licence"] and meta["aoi"]["type"] == "FeatureCollection"


def test_holes_and_detail(client: TestClient) -> None:
    holes = client.get("/api/holes").json()
    assert len(holes) == 1 and holes[0]["hole_id"] == "S-2-9" and holes[0]["rows"] == 3
    assert holes[0]["warnings"] >= 1  # the 40-60 interval partly overlaps 0-45
    d = client.get(f"/api/holes/{holes[0]['hole_uid']}").json()
    assert [r["from_m"] for r in d["lithology"]] == [0.0, pytest.approx(12.192)]
    assert d["lithology"][1]["flags"][0]["code"] == "overlapping_interval"
    assert d["assays"][0]["au_gpt"] == pytest.approx(0.24 * 34.2857, rel=1e-4)
    assert client.get("/api/holes/nope").status_code == 404


def test_review_through_api(client: TestClient) -> None:
    uid = client.get("/api/holes").json()[0]["hole_uid"]
    row = client.get(f"/api/holes/{uid}").json()["assays"][0]
    r = client.post(
        "/api/review/edit",
        json={"table": "assays", "row_id": row["row_id"], "field": "au_gpt", "value": "8.2",
              "reviewer": "ahmed", "note": "re-read"},
    )  # fmt: skip
    assert r.status_code == 200 and r.json()["row"]["au_gpt"] == 8.2
    bad = client.post(
        "/api/review/edit",
        json={"table": "assays", "row_id": row["row_id"], "field": "au_gpt", "value": "x", "reviewer": "a"},
    )
    assert bad.status_code == 400
    lith_row = client.get(f"/api/holes/{uid}").json()["lithology"][1]
    ok = client.post(
        "/api/review/status",
        json={"table": "lithology", "row_id": lith_row["row_id"], "status": "rejected", "reviewer": "ahmed"},
    )
    assert ok.status_code == 200
    queue = client.get("/api/review/queue").json()
    assert all(q["row_id"] != lith_row["row_id"] for q in queue)  # reviewed rows leave the queue
    log = client.get("/api/review/log").json()
    assert {e["action"] for e in log} == {"edit", "reject"}


def test_page_image_and_size(client: TestClient) -> None:
    r = client.get("/api/documents/GM 1/pages/1.png?dpi=60")
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
    assert client.get("/api/documents/GM 1/pages/9.png").status_code == 404
    assert client.get("/api/documents/GM 1/pages/1/size").json() == {"width_pt": 612.0, "height_pt": 792.0}


def test_export_zip(client: TestClient) -> None:
    r = client.post("/api/export?include=all")
    assert r.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert {n.split("/")[-1] for n in names} >= {"collar.csv", "lithology.csv", "assay.csv", "metadata.json"}


def test_operations(client: TestClient) -> None:
    ops = client.get("/api/operations").json()
    assert ops["summary"]["holes"] == 1 and ops["usage"] == []


def test_add_missing_row(client: TestClient) -> None:
    uid = client.get("/api/holes").json()[0]["hole_uid"]
    r = client.post(
        "/api/review/add-row",
        json={"table": "lithology", "hole_uid": uid, "page": 1, "from_raw": "60.0", "to_raw": "62.5",
              "description_raw": "Quartz vein", "reviewer": "ahmed", "note": "missed by the model"},
    )  # fmt: skip
    assert r.status_code == 200
    rows = client.get(f"/api/holes/{uid}").json()["lithology"]
    added = [x for x in rows if x["method"] == "manual"]
    assert len(added) == 1 and added[0]["from_m"] == pytest.approx(18.288)  # 60 ft
    assert added[0]["flags"][0]["code"] == "added_by_reviewer"
    zipped = zipfile.ZipFile(io.BytesIO(client.post("/api/export?include=all").content))
    lith = next(n for n in zipped.namelist() if n.endswith("lithology.csv"))
    assert "Quartz vein" in zipped.read(lith).decode()
    bad = client.post(
        "/api/review/add-row", json={"table": "lithology", "hole_uid": "nope", "page": 1, "reviewer": "a"}
    )
    assert bad.status_code == 400


def test_gold_price_converts_dollar_assays(client: TestClient) -> None:
    with connect(api.settings().data_dir) as con:
        payload = page([header("S-2-9")], unit="ft", assays=[assay("50.0", "55.0", "7.00", "$")])
        con.execute(
            "insert into extractions values ('GM 1', 2, 'claude_cli', 'haiku', 'v', 'k2', 'ok', ?, null, "
            "false, current_timestamp)",
            [json.dumps(payload)],
        )
        normalize_document(con, "GM 1")
    uid = client.get("/api/holes").json()[0]["hole_uid"]

    def dollar_row() -> tuple[dict[str, object], dict[str, object]]:
        d = client.get(f"/api/holes/{uid}").json()
        return d, next(a for a in d["assays"] if a["au_value_raw"] == "7.00")

    d, row = dollar_row()
    assert d["gold_price"] is None and row["au_gpt"] is None
    assert "au_dollar_value" in [f["code"] for f in row["flags"]]  # type: ignore[attr-defined]

    ok = client.post(
        "/api/review/gold-price",
        json={
            "doc_id": "GM 1",
            "price_per_oz": 35.0,
            "evidence": "p. 2: gold at $35.00",
            "reviewer": "ahmed",
        },
    )
    assert ok.status_code == 200
    d, row = dollar_row()
    assert row["au_gpt"] == pytest.approx(7.0 / 35.0 * 34.2857, rel=1e-4)  # 0.2 oz/t
    codes = [f["code"] for f in row["flags"]]  # type: ignore[attr-defined]
    assert "au_from_dollar_value" in codes and "au_dollar_value" not in codes
    assert d["gold_price"]["price_per_oz"] == 35.0  # type: ignore[index]
    assert any(e["field"] == "gold_price_per_oz" for e in client.get("/api/review/log").json())

    assert (
        client.post(
            "/api/review/gold-price", json={"doc_id": "GM 1", "price_per_oz": 0, "reviewer": "ahmed"}
        ).status_code
        == 422
    )
    client.post("/api/review/gold-price", json={"doc_id": "GM 1", "price_per_oz": None, "reviewer": "ahmed"})
    assert dollar_row()[1]["au_gpt"] is None  # cleared: back to unconverted
