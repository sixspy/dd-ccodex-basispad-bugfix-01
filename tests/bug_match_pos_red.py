"""修链甲红〈漏仓修锚〉：撮合成功必须同票写仓位边；缺仓位边则整笔回滚。

复现夹具起笔「撮合成功但仓位未变」：
  甲红① 盯正式成交在而正式仓位未改（漏仓本体）；
  甲红② 盯仓位边写不进时成交必须整笔回滚、正式成交零增（甲路径口径）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import db as dbmod  # noqa: E402

DB_FILE = ROOT / "data" / "test_bug_pos.db"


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


def _ticket_by_code(client, headers, code):
    for t in client.get("/api/tickets", headers=headers).json():
        if t["code"] == code:
            return t
    raise AssertionError(f"委托不存在: {code}")


def test_match_writes_position_edge_same_ticket(client):
    """甲红①：成交正式在 ⇒ 仓位正式同票改（TKT-0003 买 200 SOL 永续）。"""
    h = _login(client)
    tkt = _ticket_by_code(client, h, "TKT-0003")
    assert tkt["status"] == "open"
    before = client.get("/api/sleeves/2", headers=h).json()
    pos_before = {p["instrument_id"]: p for p in before["positions"]}[3]
    assert pos_before["qty"] == 50  # 种子仓
    fills_before = len(client.get("/api/matcher/fills", headers=h).json())

    r = client.post(
        "/api/matcher/match", headers=h, json={"ticket_id": tkt["id"], "fill_qty": 200}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ticket_status"] == "filled"
    # 成交与仓位同票：撮合回报必须带回仓位边
    assert "position" in body, "撮合回报缺仓位边（同票核对失败）"
    pos = body["position"]
    assert pos["qty"] == pytest.approx(250.0)  # 50 + 200
    assert pos["avg_entry"] == pytest.approx(147.0)  # (50*145 + 200*147.5)/250

    fills_after = client.get("/api/matcher/fills", headers=h).json()
    assert len(fills_after) == fills_before + 1

    after = client.get("/api/sleeves/2", headers=h).json()
    pos_after = {p["instrument_id"]: p for p in after["positions"]}[3]
    assert pos_after["qty"] == pytest.approx(250.0), "成交在而仓位未改（漏仓）"

    # 保证金按新仓计：250 * 148.25 / 4
    states = client.get("/api/margin/states", headers=h).json()
    st = {s["sleeve_id"]: s for s in states}[2]
    assert st["used_margin"] == pytest.approx(250 * 148.25 / 4, rel=1e-6)

    # 对账：不得有缺仓位边
    summary = client.get("/api/recon/summary", headers=h)
    assert summary.status_code == 200
    assert summary.json()["missing_position_edge"] == 0


def test_missing_position_edge_rolls_back_whole_fill(client):
    """甲红②：仓位边写不进 ⇒ 成交整笔回滚，正式成交零增（甲路径口径）。"""
    h = _login(client)
    adm = _login(client, "admin", "admin123")
    tkt = _ticket_by_code(client, h, "TKT-0004")  # 簿3 标的1 无种子仓 → 走 INSERT 仓位边
    assert tkt["status"] == "open"
    fills_before = len(client.get("/api/matcher/fills", headers=h).json())

    # 复现夹具：给 positions INSERT 埋故障，模拟仓位边写不进
    with dbmod.connect() as conn:
        conn.execute(
            "CREATE TRIGGER sabotage_pos_edge BEFORE INSERT ON positions"
            " BEGIN SELECT RAISE(FAIL, 'sabotage: pos edge blocked'); END"
        )
        conn.commit()
    try:
        r = client.post("/api/matcher/match", headers=adm, json={"ticket_id": tkt["id"]})
        assert r.status_code in (409, 500), r.text
    finally:
        with dbmod.connect() as conn:
            conn.execute("DROP TRIGGER IF EXISTS sabotage_pos_edge")
            conn.commit()

    # 整笔回滚：正式成交零增、委托仍 open、仓位边不存在
    fills_after = client.get("/api/matcher/fills", headers=h).json()
    assert len(fills_after) == fills_before, "缺仓位边却留下正式成交（回滚失败）"
    tkt_after = _ticket_by_code(client, h, "TKT-0004")
    assert tkt_after["status"] == "open"
    assert tkt_after["filled_qty"] == 0
    sleeve3 = client.get("/api/sleeves/3", headers=h).json()
    assert all(p["instrument_id"] != 1 for p in sleeve3["positions"])
    # 回滚留痕
    logs = client.get("/api/audit", headers=h, params={"action": "match_rollback"}).json()
    assert any(
        str(tkt["id"]) in row["entity_id"] for row in logs
    ), "整笔回滚须留审计痕（match_rollback）"
