"""修链乙红〈漏仓修锚〉：保证金页/总览不得把无仓边成交当成已建仓假绿。

复现夹具起笔「撮合成功但仓位未变」：直写正式成交、仓位边静默，
盯保证金页与总览的建仓齐套灯必须报缺边而非假绿。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import db as dbmod  # noqa: E402

DB_FILE = ROOT / "data" / "test_bug_margin.db"


@pytest.fixture(scope="module")
def client():
    prev = dbmod.DB_PATH
    dbmod.DB_PATH = DB_FILE
    if DB_FILE.exists():
        DB_FILE.unlink()
    dbmod.init_db()
    from app import app  # noqa: E402

    with TestClient(app) as c:
        yield c
    dbmod.DB_PATH = prev


def _login(client, username="trader", password="trader123"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def defect(client):
    """复现夹具「撮合成功但仓位未变」：簿3 标的1 落正式成交 FIL-90001，仓位边静默。"""
    h = _login(client)
    with dbmod.connect() as conn:
        conn.execute(
            "INSERT INTO fills(code,ticket_id,sleeve_id,instrument_id,side,price,qty,fee,"
            "source,created_at,note) VALUES('FIL-90001',NULL,3,1,'buy',67000,0.3,4.02,"
            "'matcher',?,?)",
            (time.time(), "复现夹具：撮合成功但仓位未变"),
        )
        conn.commit()
    return {"sleeve_id": 3, "instrument_id": 1, "qty": 0.3, "code": "FIL-90001", "headers": h}


def test_recon_flags_missing_position_edge(client, defect):
    """乙红①：对账服务必须指认缺仓位边（成交在而仓位未改）。"""
    r = client.get("/api/recon/positions", headers=defect["headers"])
    assert r.status_code == 200
    pair = {(row["sleeve_id"], row["instrument_id"]): row for row in r.json()}[(3, 1)]
    assert pair["status"] == "missing_position_edge"
    assert pair["divergence"] == pytest.approx(-0.3)
    assert "FIL-90001" in pair["fill_codes"]


def test_margin_page_not_fake_green(client, defect):
    """乙红②：保证金页不得把无仓边成交当成已建仓假绿。"""
    r = client.get("/api/margin/states", headers=defect["headers"])
    assert r.status_code == 200
    st = {row["sleeve_id"]: row for row in r.json()}[3]
    assert st.get("pos_edge_status") == "missing_position_edge", "保证金页缺仓位边假绿"
    summary = client.get("/api/recon/summary", headers=defect["headers"]).json()
    assert summary["missing_position_edge"] >= 1
    assert summary["ok"] is False


def test_dashboard_summary_real_recon(client, defect):
    """乙红③：总览建仓齐套数必须实账核对，禁止以成交行数冒充。"""
    r = client.get("/api/dashboard/summary", headers=defect["headers"])
    assert r.status_code == 200
    body = r.json()
    assert body.get("pos_edge_missing", 0) >= 1, "总览假绿：缺仓位边未曝光"
