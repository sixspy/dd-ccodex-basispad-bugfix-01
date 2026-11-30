"""仓位对账服务：成交 ↔ 仓位边逐对实账核对。

缺陷侧假灯另挂本服务：建仓齐套与否只能由本服务按 fills ↔ positions
实账核对产出，任何页面/看板不得以成交行数冒充仓位边（禁假绿）。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from auth import current_user
from db import connect

router = APIRouter(prefix="/api/recon", tags=["recon"])

EPS = 1e-9

# 严重度：缺仓位边 > 仓边超出 > 齐套
_RANK = {"synced": 0, "orphan_position": 1, "missing_position_edge": 2}


def position_recon(conn) -> list[dict]:
    """逐 (sleeve_id, instrument_id) 对账。

    divergence = 正式仓位 - 成交 signed 合计：
      < 0 → missing_position_edge（成交在而仓位未改，漏仓）
      > 0 → orphan_position（仓位超出成交，建仓/遗留边）
      = 0 → synced（成交与仓位同票齐套）
    """
    fill_sum: dict[tuple[int, int], float] = {}
    fill_codes: dict[tuple[int, int], list[str]] = {}
    for f in conn.execute(
        "SELECT sleeve_id,instrument_id,side,qty,code FROM fills"
    ).fetchall():
        key = (f["sleeve_id"], f["instrument_id"])
        signed = f["qty"] if f["side"] == "buy" else -f["qty"]
        fill_sum[key] = fill_sum.get(key, 0.0) + signed
        fill_codes.setdefault(key, []).append(f["code"])
    pos_qty = {
        (p["sleeve_id"], p["instrument_id"]): p["qty"]
        for p in conn.execute("SELECT sleeve_id,instrument_id,qty FROM positions").fetchall()
    }
    rows = []
    for key in sorted(set(fill_sum) | set(pos_qty)):
        fs = fill_sum.get(key, 0.0)
        pq = pos_qty.get(key, 0.0)
        div = pq - fs
        if abs(div) <= EPS:
            status = "synced"
        elif div < 0:
            status = "missing_position_edge"
        else:
            status = "orphan_position"
        rows.append(
            {
                "sleeve_id": key[0],
                "instrument_id": key[1],
                "fill_qty_sum": round(fs, 10),
                "position_qty": round(pq, 10),
                "divergence": round(div, 10),
                "status": status,
                "fill_codes": fill_codes.get(key, []),
            }
        )
    return rows


def recon_summary(conn) -> dict:
    rows = position_recon(conn)
    missing = sum(1 for r in rows if r["status"] == "missing_position_edge")
    orphan = sum(1 for r in rows if r["status"] == "orphan_position")
    synced = sum(1 for r in rows if r["status"] == "synced")
    return {
        "pairs": len(rows),
        "synced": synced,
        "missing_position_edge": missing,
        "orphan_position": orphan,
        "ok": missing == 0,
    }


def edge_status_by_sleeve(conn) -> dict[int, dict]:
    """按策略簿汇总最差仓位边状态（缺边优先），供保证金页/策略簿页引用。"""
    out: dict[int, dict] = {}
    for r in position_recon(conn):
        sid = r["sleeve_id"]
        cur = out.get(sid)
        if cur is None:
            out[sid] = {"pos_edge_status": r["status"], "pos_edge_divergence": r["divergence"]}
            continue
        if _RANK[r["status"]] > _RANK[cur["pos_edge_status"]]:
            cur["pos_edge_status"] = r["status"]
            cur["pos_edge_divergence"] = r["divergence"]
        elif r["status"] == cur["pos_edge_status"] and r["status"] != "synced":
            cur["pos_edge_divergence"] = round(cur["pos_edge_divergence"] + r["divergence"], 10)
    return out


@router.get("/positions")
def list_position_recon(user=Depends(current_user)):
    with connect() as conn:
        return position_recon(conn)


@router.get("/summary")
def get_recon_summary(user=Depends(current_user)):
    with connect() as conn:
        return recon_summary(conn)
