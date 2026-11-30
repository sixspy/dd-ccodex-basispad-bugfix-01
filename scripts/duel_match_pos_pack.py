"""锁压脚本 duel_match_pos_pack：双会话抢「撮合写仓互斥」。

每轮：新建一笔委托，admin 与 trader 双线程并发全量撮合同一委托，
校验：恰一成一败（200/409）、正式成交恰 +1（败方零增）、
仓位边与成交同票齐套（recon 无 missing_position_edge）。
任一校验失败即非零退出。

用法：DUEL_ROUNDS=20 python scripts/duel_match_pos_pack.py
"""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import db as dbmod  # noqa: E402

DB_FILE = ROOT / "data" / "duel_pack.db"
ROUNDS = int(os.environ.get("DUEL_ROUNDS", "20"))


def main() -> int:
    prev = dbmod.DB_PATH
    dbmod.DB_PATH = DB_FILE
    if DB_FILE.exists():
        DB_FILE.unlink()
    dbmod.init_db()
    from app import app  # noqa: E402
    from fastapi.testclient import TestClient  # noqa: E402

    fails: list = []
    try:
        with TestClient(app) as client:

            def login(u: str, p: str) -> dict:
                r = client.post("/api/auth/login", json={"username": u, "password": p})
                assert r.status_code == 200, r.text
                return {"Authorization": f"Bearer {r.json()['token']}"}

            trader = login("trader", "trader123")
            admin = login("admin", "admin123")

            for i in range(ROUNDS):
                code = f"TKT-DUEL-{i + 1:04d}"
                r = client.post(
                    "/api/tickets",
                    headers=trader,
                    json={
                        "code": code,
                        "sleeve_id": 1,
                        "instrument_id": 1,
                        "side": "buy",
                        "order_type": "limit",
                        "price": 67000,
                        "qty": 0.05,
                        "leverage": 5,
                    },
                )
                assert r.status_code == 200, r.text
                tid = r.json()["id"]
                fills_before = len(client.get("/api/matcher/fills", headers=trader).json())

                barrier = threading.Barrier(2)
                results: list[int] = []

                def worker(headers: dict) -> None:
                    barrier.wait()
                    with TestClient(app) as c:
                        resp = c.post(
                            "/api/matcher/match",
                            headers=headers,
                            json={"ticket_id": tid},
                        )
                    results.append(resp.status_code)

                threads = [threading.Thread(target=worker, args=(h,)) for h in (trader, admin)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()

                fills_after = len(client.get("/api/matcher/fills", headers=trader).json())
                delta = fills_after - fills_before
                if sorted(results) != [200, 409] or delta != 1:
                    fails.append((code, sorted(results), f"fills_delta={delta}"))

            recon = client.get("/api/recon/positions", headers=trader).json()
            missing = [r for r in recon if r["status"] == "missing_position_edge"]
            summary = client.get("/api/recon/summary", headers=trader).json()
    finally:
        dbmod.DB_PATH = prev

    print(
        f"duel_match_pos_pack: rounds={ROUNDS} duel_fails={len(fails)} "
        f"missing_position_edge={len(missing)} recon={summary}"
    )
    for f in fails:
        print("  DUEL-FAIL", f)
    for m in missing:
        print("  MISSING-EDGE", m)
    if fails or missing:
        print("RESULT: FAIL")
        return 1
    print("RESULT: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
