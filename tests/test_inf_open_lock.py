# -*- coding: utf-8 -*-
"""INF-OPEN 收口锁回归测试。

覆盖任务书点名的三场事故：
- 失败测甲：展档主行已立而膨胀流未收口、展档挂靠边已占 -> 写口整笔拒绝，证据行仍立；
- 失败测乙：校验排队对账把未收口展档刷成可核验假绿 -> 排队灯态必须红（且独立于归档筛选）；
- 争用失败测：同膨胀单经“解压列表路 / 归档详情路”两路并发抢展档 -> 仅一笔成功，
  主行与边键同事务不撕裂。

另覆盖：收口后唯一现行态翻转、影子意图收口后不得翻绿、HTTP 路由与权限。
"""
from __future__ import annotations

import json
import threading

import pytest

import http_core
from db import connect, now_iso


# --------------------------------------------------------------------------- #
# 工具
# --------------------------------------------------------------------------- #

@pytest.fixture()
def lab(tmp_path, monkeypatch):
    """每个用例独立 SQLite 数据目录（不碰 /data，不依赖外部服务）。"""
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MALFRAME_DATA", str(data_dir))
    import db
    monkeypatch.setattr(db, "DATA", data_dir)
    monkeypatch.setattr(db, "DB_PATH", data_dir / "malframe.sqlite3")
    db.ensure_db()
    from auth import ensure_users
    ensure_users()
    from seed import seed_data
    seed_data()
    return data_dir


def call(method: str, path: str, body=None, token: str | None = None):
    headers = {"X-Malframe-Token": token} if token else {}
    st, raw, _ct, _setc, _delc, _redir = http_core.handle(
        method, path, body if body is not None else {}, {}, headers
    )
    data = json.loads(raw.decode("utf-8")) if raw else None
    return st, data


def login(username: str = "admin", password: str = "admin123") -> str:
    st, data = call("POST", "/api/login", {"username": username, "password": password})
    assert st == 200, data
    return data["token"]


def seed_incident(job_no: str = "INF-OPEN", arc_no: str = "ARC-OPEN",
                  chk_no: str = "CHK-OPEN", job_status: str = "试解",
                  chk_status: str = "正式", expect: str = "aa" * 32,
                  got: str = "aa" * 32, inner: float = 128.0) -> None:
    """直接落事故现场：未收口膨胀主档 + 已立影子展档主行 + 已占校验预占边（假绿态）。"""
    ts = now_iso()
    with connect() as conn:
        conn.execute(
            "INSERT INTO inflate_job(job_no,frame_no,algo,ratio,status,note,actor,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            [job_no, "FRM-" + job_no, "zlib", 3.1, job_status, "事故膨胀流未收口", "setup", ts, ts],
        )
        conn.execute(
            "INSERT INTO archive_expand(arc_no,job_no,inner_count,depth,status,note,actor,"
            "created_at,updated_at,ledger_state) VALUES (?,?,?,?,?,?,?,?,?,?)",
            [arc_no, job_no, inner, 3.0, "待展", "失败测甲：展档主行已立（影子）", "setup", ts, ts, ""],
        )
        conn.execute(
            "INSERT INTO checksum_verify(chk_no,arc_no,algo,expect_hex,got_hex,status,note,actor,"
            "created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            [chk_no, arc_no, "sha256", expect, got, chk_status,
             "失败测乙：对账曾刷成可核验假绿", "setup", ts, ts],
        )
        conn.commit()


def board_key(token: str, job_no: str) -> dict:
    st, data = call("GET", "/api/chain/locks", token=token)
    assert st == 200, data
    for k in data["keys"]:
        if k["job_no"] == job_no:
            return k
    raise AssertionError(f"board 缺少键 {job_no}: {[k['job_no'] for k in data['keys']]}")


def counts() -> dict:
    with connect() as conn:
        return {
            "jobs": conn.execute("SELECT COUNT(*) c FROM inflate_job").fetchone()["c"],
            "arcs": conn.execute("SELECT COUNT(*) c FROM archive_expand").fetchone()["c"],
            "chks": conn.execute("SELECT COUNT(*) c FROM checksum_verify").fetchone()["c"],
            "claims": conn.execute("SELECT COUNT(*) c FROM expand_claim").fetchone()["c"],
            "formal_arcs": conn.execute(
                "SELECT COUNT(*) c FROM archive_expand WHERE ledger_state='formal'").fetchone()["c"],
            "shadow_arcs": conn.execute(
                "SELECT COUNT(*) c FROM archive_expand WHERE ledger_state='shadow'").fetchone()["c"],
        }


# --------------------------------------------------------------------------- #
# 失败测甲：主行已立、流未收口、边已占 -> 整笔拒绝且证据保留
# --------------------------------------------------------------------------- #

def test_failure_a_expand_rejected_while_inflate_open(lab):
    token = login()
    seed_incident()
    before = counts()

    # 三条展档写口（专用归档路 / 解压路别名 / 通用 archives POST）都必须整笔拒绝
    for path, body in (
        ("/api/archives/expand", {"job_no": "INF-OPEN", "arc_no": "ARC-NEW-A"}),
        ("/api/inflate/expand", {"job_no": "INF-OPEN", "arc_no": "ARC-NEW-B"}),
        ("/api/archives", {"arc_no": "ARC-NEW-C", "job_no": "INF-OPEN",
                          "inner_count": 9, "depth": 1, "status": "待展"}),
    ):
        st, data = call("POST", path, body, token=token)
        assert st == 409, (path, st, data)
        assert data["code"] == "INFLATE_NOT_CLOSED", data
        assert "未收口" in data["error"] and "整笔拒绝" in data["error"], data
        assert data["lock_state"] == "locked"
        assert data["reject_reason"]  # 展档拒因非空

    after = counts()
    # 拒绝不得新立主行/边/占位
    assert after == before, (before, after)

    # 事故证据仍在：展档主行仍立、挂靠边已占
    key = board_key(token, "INF-OPEN")
    assert key["state"] == "locked"
    assert key["closed"] is False
    assert key["expandable"] is False
    assert key["current_badge"] == "未收口·收口锁"
    assert "展档拒因" or key["reject_reason"]
    arcs = {a["arc_no"]: a for a in key["archives"]}
    assert "ARC-OPEN" in arcs and arcs["ARC-OPEN"]["shadow"] is True
    edge_nos = [e["chk_no"] for e in arcs["ARC-OPEN"]["edges"]]
    assert "CHK-OPEN" in edge_nos  # 展档挂靠边已占
    chk = arcs["ARC-OPEN"]["edges"][0]
    assert chk["lamp"] == "red" and chk["kit_ready"] is False

    # 通用列表接口里事故行也仍然可读（主行仍立）
    st, rows = call("GET", "/api/archives", token=token)
    assert st == 200
    assert any(r["arc_no"] == "ARC-OPEN" for r in rows["items"])
    st, rows = call("GET", "/api/checksums", token=token)
    assert any(r["chk_no"] == "CHK-OPEN" for r in rows["items"])


# --------------------------------------------------------------------------- #
# 失败测乙：校验排队不得把未收口展档刷成可核验假绿
# --------------------------------------------------------------------------- #

def test_failure_b_checksum_queue_fake_green_corrected(lab):
    token = login()
    # 即便校验行存储态=正式、摘要完全一致（旧对账会据此亮齐套绿）
    seed_incident(chk_status="正式", expect="bb" * 32, got="bb" * 32)

    st, queue = call("GET", "/api/checksums/queue", token=token)
    assert st == 200
    row = next(r for r in queue["items"] if r["chk_no"] == "CHK-OPEN")
    assert row["lamp"] == "red", row
    assert row["kit_ready"] is False
    assert row["fake_green"] is True
    assert "收口锁" in row["lamp_text"] or "未收口" in row["reason"]
    assert "可核验齐套" not in row["lamp_text"]

    # 对账报告必须点名假绿
    st, rec = call("GET", "/api/chain/reconcile", token=token)
    assert st == 200
    assert [g["chk_no"] for g in rec["false_greens"]] == ["CHK-OPEN"]
    assert rec["shadow_expands"] >= 1
    assert rec["queue_lamps"]["red"] >= 1

    # 只走校验排队自身接口（不经过任何归档列表筛选），假绿仍红
    st, locks = call("GET", "/api/chain/locks", token=token)
    k = next(k for k in locks["keys"] if k["job_no"] == "INF-OPEN")
    assert k["green_edge_count"] == 0
    assert k["red_edge_count"] >= 1


def test_failure_b_seeded_chain_also_red(lab):
    """基线种子 INF-01/ARC-01/CHK-01（试解+待展+待验且摘要不符）三面同红。"""
    token = login()
    st, queue = call("GET", "/api/checksums/queue", token=token)
    chk01 = next(r for r in queue["items"] if r["chk_no"] == "CHK-01")
    assert chk01["lamp"] == "red"
    key = board_key(token, "INF-01")
    assert key["state"] == "locked"
    assert key["archives"][0]["arc_no"] == "ARC-01"


# --------------------------------------------------------------------------- #
# 争用失败测：两路抢同一膨胀单，只许一笔成功，主行+边+占位不撕裂
# --------------------------------------------------------------------------- #

def _race(token: str, job_no: str, n: int = 12):
    barrier = threading.Barrier(n)
    results: list[tuple[int, dict]] = []
    lock = threading.Lock()

    def worker(i: int):
        path = "/api/archives/expand" if i % 2 == 0 else "/api/inflate/expand"
        body = {"job_no": job_no, "arc_no": f"ARC-RACE-{i:02d}"}
        barrier.wait()
        st, data = call("POST", path, body, token=token)
        with lock:
            results.append((st, data))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


def test_contention_two_routes_single_winner(lab):
    token = login()
    # 先把竞争单收口（竞争发生在可展档窗口；未收口竞争另测）
    st, data = call("POST", "/api/inflate", {
        "job_no": "INF-RACE", "frame_no": "FRM-RACE", "algo": "zlib",
        "ratio": 2.0, "status": "已封"}, token=token)
    assert st == 200, data
    # 直接以已封状态建单即收口态；board 应立即 open
    key = board_key(token, "INF-RACE")
    assert key["state"] == "open" and key["expandable"] is True

    results = _race(token, "INF-RACE", n=12)
    wins = [r for r in results if r[0] == 200]
    loses = [r for r in results if r[0] != 200]
    assert len(wins) == 1, results
    assert all(st == 409 and d["code"] == "EXPAND_CLAIMED" for st, d in loses), results
    win_arc = wins[0][1]["archive"]["arc_no"]

    c = counts()
    # 同一业务键只有一笔正式主行 + 一个占位（边也只有该笔同事务立的一条）
    with connect() as conn:
        arcs = conn.execute(
            "SELECT * FROM archive_expand WHERE job_no=? AND ledger_state='formal'",
            ("INF-RACE",)).fetchall()
        claims = conn.execute("SELECT * FROM expand_claim WHERE job_no=?", ("INF-RACE",)).fetchall()
        edges = conn.execute(
            "SELECT * FROM checksum_verify WHERE arc_no IN (SELECT arc_no FROM archive_expand WHERE job_no=?)",
            ("INF-RACE",)).fetchall()
    assert len(arcs) == 1 and arcs[0]["arc_no"] == win_arc
    assert len(claims) == 1 and claims[0]["arc_no"] == win_arc
    assert len(edges) == 1 and edges[0]["chk_no"] == claims[0]["chk_no"]
    assert c["claims"] == 1

    # 三面台账一致：键态 done，对账平衡，占位与主行勾稽
    key = board_key(token, "INF-RACE")
    assert key["state"] == "done"
    assert key["current_badge"] == "已展档·现行态"
    assert key["claim"]["arc_no"] == win_arc
    st, rec = call("GET", "/api/chain/reconcile", token=token)
    assert st == 200 and rec["consistent"] is True, rec
    assert rec["claim_tie_ok"] is True


def test_contention_while_still_open_all_rejected(lab):
    token = login()
    seed_incident(job_no="INF-RACE-OPEN", arc_no="ARC-RACE-OPEN", chk_no="CHK-RACE-OPEN")
    before = counts()
    results = _race(token, "INF-RACE-OPEN", n=10)
    assert all(st == 409 and d["code"] == "INFLATE_NOT_CLOSED" for st, d in results), results
    assert counts() == before


# --------------------------------------------------------------------------- #
# 状态口径翻转 + 权限 + 端到端 happy path
# --------------------------------------------------------------------------- #

def test_close_then_expand_flips_single_current_state(lab):
    token = login()
    seed_incident()  # INF-OPEN 未收口 + 影子 ARC-OPEN/CHK-OPEN

    # 收口动作（专用写口）
    st, data = call("POST", "/api/inflate/close", {"job_no": "INF-OPEN"}, token=token)
    assert st == 200, data
    assert data["sealed"] is True and data["frozen_shadows"] == 1

    key = board_key(token, "INF-OPEN")
    assert key["state"] == "open"
    assert key["current_badge"] == "已收口·可展档"
    assert key["expandable"] is True
    # 旧影子行被冻结，其假绿边仍红 —— 收口后旧意图不得翻绿/点亮
    arc_open = next(a for a in key["archives"] if a["arc_no"] == "ARC-OPEN")
    assert arc_open["ledger"] == "shadow"
    assert arc_open["edges"][0]["lamp"] == "red"

    # 收口后用归档详情路执行新展档 -> 成功，键态 done
    st, data = call("POST", "/api/archives/expand",
                    {"job_no": "INF-OPEN", "inner_count": 256, "depth": 2}, token=token)
    assert st == 200, data
    new_arc = data["archive"]["arc_no"]
    assert data["archive"]["ledger_state"] == "formal"
    assert data["edge"]["status"] == "预占"

    key = board_key(token, "INF-OPEN")
    assert key["state"] == "done"
    assert key["current_badge"] == "已展档·现行态"
    # 键级徽标只有一种现行态：open 徽标文案不得出现在 done 键
    assert "可展档" not in key["current_badge"]
    st, rec = call("GET", "/api/chain/reconcile", token=token)
    assert rec["consistent"] is True
    # 旧 CHK-OPEN 仍被记为假绿/红灯，新预占边为黄灯
    queue = call("GET", "/api/checksums/queue", token=token)[1]["items"]
    lamps = {r["chk_no"]: r["lamp"] for r in queue}
    assert lamps["CHK-OPEN"] == "red"
    assert lamps[data["edge"]["chk_no"]] == "amber"


def test_observer_cannot_write_but_can_read(lab):
    token = login("observer", "admin123")
    seed_incident()
    st, data = call("POST", "/api/archives/expand", {"job_no": "INF-OPEN"}, token=token)
    assert st == 403
    st, _ = call("GET", "/api/chain/locks", token=token)
    assert st == 200
    # 未登录
    st, _ = call("GET", "/api/chain/locks")
    assert st == 401
    st, _ = call("POST", "/api/inflate/close", {"job_no": "INF-OPEN"})
    assert st == 401


def test_board_endpoints_shape(lab):
    token = login()
    for path in ("/api/archives/board", "/api/inflate/board", "/api/checksums/board"):
        st, data = call("GET", path, token=token)
        assert st == 200, (path, data)
        assert "locks" in data and "reconcile" in data
