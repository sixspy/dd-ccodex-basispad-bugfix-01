"""修链争用红〈漏仓修锚〉：双会话抢「撮合写仓互斥」，败方只留争用痕不得伪造成功。

无锁双成为缺陷态：同一委托被两会话同时撮合成功、正式成交双增、仓位边双写。
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import db as dbmod  # noqa: E402

DB_FILE = ROOT / "data" / "test_bug_race.db"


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


def _login(client, username, password):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _mk_ticket(client, headers, code, qty=0.2):
    r = client.post(
        "/api/tickets",
        headers=headers,
        json={
            "code": code,
            "sleeve_id": 1,
            "instrument_id": 1,
            "side": "buy",
            "order_type": "limit",
            "price": 67000,
            "qty": qty,
            "leverage": 5,
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_lock_loser_leaves_only_contention_trace(client):
    """争用红①：持锁方在位，抢锁方 409、正式成交零增、只留争用痕。"""
    trader = _login(client, "trader", "trader123")
    admin = _login(client, "admin", "admin123")
    tkt = _mk_ticket(client, trader, "TKT-DUEL-LOCK")
    resource = f"ticket:{tkt['id']}"
    r = client.post(
        "/api/locks/acquire",
        headers=admin,
        json={"resource": resource, "reason": "duel", "ttl_sec": 60},
    )
    assert r.status_code == 200
    fills_before = len(client.get("/api/matcher/fills", headers=trader).json())

    r2 = client.post("/api/matcher/match", headers=trader, json={"ticket_id": tkt["id"]})
    assert r2.status_code == 409, r2.text
    fills_after = client.get("/api/matcher/fills", headers=trader).json()
    assert len(fills_after) == fills_before, "争用败方伪造成功（成交正式增）"

    logs = client.get(
        "/api/audit", headers=trader, params={"action": "match_contention"}
    ).json()
    mine = [
        row
        for row in logs
        if row["actor"] == "trader"
        and row["action"] == "match_contention"
        and str(tkt["id"]) in row["entity_id"]
    ]
    assert mine, "争用败方须留争用痕（match_contention）"

    r3 = client.post("/api/locks/release", headers=admin, json={"resource": resource})
    assert r3.status_code == 200
    r4 = client.post("/api/matcher/match", headers=trader, json={"ticket_id": tkt["id"]})
    assert r4.status_code == 200, r4.text


def test_duel_threads_exactly_one_official(client):
    """争用红②：双会话线程级抢同一委托，恰一成一败，仓位边与成交同票。"""
    trader = _login(client, "trader", "trader123")
    admin = _login(client, "admin", "admin123")
    tkt = _mk_ticket(client, trader, "TKT-DUEL-THR", qty=0.2)
    fills_before = len(client.get("/api/matcher/fills", headers=trader).json())

    from app import app  # noqa: E402

    barrier = threading.Barrier(2)
    results = []

    def worker(headers):
        barrier.wait()
        with TestClient(app) as c:
            resp = c.post(
                "/api/matcher/match", headers=headers, json={"ticket_id": tkt["id"]}
            )
        results.append(resp.status_code)

    threads = [threading.Thread(target=worker, args=(h,)) for h in (trader, admin)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(results) == [200, 409], f"双会话抢锁须恰一成一败: {results}"
    fills = client.get("/api/matcher/fills", headers=trader).json()
    mine = [f for f in fills if f["ticket_id"] == tkt["id"]]
    assert len(mine) == 1, "无锁双成：同一委托落下多笔正式成交"
    assert len(fills) == fills_before + 1

    # 仓位边与成交同票：簿1 标的1 对账必须齐套
    pair = client.get("/api/recon/positions", headers=trader).json()
    row = {(r["sleeve_id"], r["instrument_id"]): r for r in pair}[(1, 1)]
    assert row["status"] == "synced", f"成交与仓位边不齐套: {row}"
    assert row["position_qty"] == pytest.approx(row["fill_qty_sum"])
