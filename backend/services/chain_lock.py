# -*- coding: utf-8 -*-
"""INF-OPEN 收口锁 · 膨胀流收口与展档写口的唯一现行口径。

业务键：膨胀单号 ``job_no``（事故键形如 ``INF-OPEN``）。

三条铁律（对应 INF-OPEN 事故面）：

1. 膨胀流未收口（``inflate_job.status`` 不在 :data:`CLOSED_INFLATE_STATUSES`）时，
   展档写口必须整笔拒绝 —— 不立展档主行、不挂校验预占边、不写串行占位。
2. 同一业务键只允许一种现行页态：未收口→``locked``（收口锁 + 展档拒因 + 不可展档）；
   收口且尚无现行展档→``open``（仅呈可展档）；展档事务已立→``done``（现行展档态）。
   未收口徽与可展档徽禁止并写；收口后的旧影子意图不得再点亮展档按钮。
3. 解压主档 / 展档边（``archive_expand``）/ 校验预占边（``checksum_verify``）
   三面同读这一份投影；校验排队的“可核验齐套”绿灯只在挂靠展档为正式态时才允许点亮，
   未收口影子展档一律红灯（假绿纠正）。

并发：进程内按业务键的 ``threading.Lock`` + SQLite ``BEGIN IMMEDIATE`` +
``expand_claim.job_no`` 主键占位，保证两名值班两路同时抢展档时只有一笔成功，
主行与边键同事务立、不撕裂。
"""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime
from typing import Any

from db import audit, connect, now_iso

# ---- 现行口径（选定后不得换边） -------------------------------------------------

#: 膨胀流“已收口”的规范状态集合。收口动作写入 ``已封``；``已完成`` 同属收口终态。
CLOSED_INFLATE_STATUSES: tuple[str, ...] = ("已封", "已完成")
#: 收口动作写入的规范状态（界面按钮文案“执行收口”）。
SEALED_STATUS = "已封"

#: 展档写口受理后展档主行的规范状态。
EXPAND_ACCEPTED_STATUS = "已展"
#: 展档同事务挂靠的校验预占边状态。
EDGE_RESERVED_STATUS = "预占"
#: 影子展档留痕标记（仅用于投影/备注，不改写历史行状态）。
SHADOW_LEDGER = "shadow"
FORMAL_LEDGER = "formal"
LEGACY_FORMAL_LEDGER = "formal_legacy"
ORPHAN_LEDGER = "orphan"

#: 校验行存储态里看起来“已核验完成”的状态 —— 若链路未收口，这些就是假绿来源。
CHECKSUM_DONE_STATUSES: tuple[str, ...] = ("正式", "已完成", "成功", "已核验", "已封", "已签发")

LOCKED = "locked"   # 未收口：收口锁 + 拒因 + 不可展档
OPEN = "open"        # 已收口、尚无现行展档：仅呈可展档
DONE = "done"       # 已收口且现行展档事务已立
MISSING = "missing"  # 展档边挂着但解压主档不存在（账实断裂）


class ChainLockError(ValueError):
    """收口锁拒绝。``http_status`` 决定写口返回码，``extra`` 原样回传台账上下文。"""

    def __init__(self, message: str, code: str = "CHAIN_LOCKED", http_status: int = 409, **extra: Any):
        super().__init__(message)
        self.message = message
        self.code = code
        self.http_status = http_status
        self.extra = extra


class InflateNotClosed(ChainLockError):
    def __init__(self, job_no: str, status: str, reason: str, **extra: Any):
        super().__init__(reason, code="INFLATE_NOT_CLOSED", http_status=409,
                         job_no=job_no, inflate_status=status, lock_state=LOCKED,
                         reject_reason=reason, **extra)


class InflateMissing(ChainLockError):
    def __init__(self, job_no: str):
        reason = f"膨胀主档不存在：{job_no}（解压列表查无此单），展档写口整笔拒绝"
        super().__init__(reason, code="INFLATE_MISSING", http_status=404,
                         job_no=job_no, lock_state=MISSING, reject_reason=reason)


class ExpandConflict(ChainLockError):
    def __init__(self, job_no: str, arc_no: str):
        reason = (f"膨胀单 {job_no} 已有现行展档 {arc_no}，串行占位已被占用；"
                  "同单两路抢展档只允许一笔成功，本笔整笔拒绝以防主行与边键撕裂")
        super().__init__(reason, code="EXPAND_CLAIMED", http_status=409,
                         job_no=job_no, arc_no=arc_no, lock_state=DONE, reject_reason=reason)


# ---- 进程内按业务键串行化 -------------------------------------------------------

_KEY_LOCKS_GUARD = threading.Lock()
_KEY_LOCKS: dict[str, threading.Lock] = {}


def key_lock(job_no: str) -> threading.Lock:
    """同一业务键的展档写口在本进程内串行（Waitress 8 线程共用一份）。"""
    key = _norm(job_no)
    with _KEY_LOCKS_GUARD:
        lk = _KEY_LOCKS.get(key)
        if lk is None:
            lk = threading.Lock()
            _KEY_LOCKS[key] = lk
        return lk


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _num(value: Any, default: float) -> float:
    try:
        if value in (None, ""):
            return float(default)
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def inflate_is_closed(status: Any) -> bool:
    return _norm(status) in CLOSED_INFLATE_STATUSES


def _hash_match(expect_hex: Any, got_hex: Any) -> bool | None:
    """True/False 表示摘要比对结果；None 表示预占边尚无摘要（不可判齐套）。"""
    exp = _norm(expect_hex).lower().replace("sha256:", "")
    got = _norm(got_hex).lower().replace("sha256:", "")
    if not exp or not got:
        return None
    return exp == got


# ---- 读模型：三面共用的收口锁台账 -----------------------------------------------

def _archive_ledger(arc: dict[str, Any], job_status_by_key: dict[str, str],
                    job_exists: set[str]) -> str:
    marker = _norm(arc.get("ledger_state"))
    if marker == FORMAL_LEDGER:
        return FORMAL_LEDGER
    if marker == SHADOW_LEDGER:
        return SHADOW_LEDGER
    job_no = _norm(arc.get("job_no"))
    if job_no not in job_exists:
        return ORPHAN_LEDGER
    # 无台账标记的历史展档行（含事故中“主行已立”的影子意图）一律按影子留痕：
    # 不得因父膨胀单事后收口而被翻成正式 —— 收口后的现行展档必须走带 claim 的新事务。
    return SHADOW_LEDGER


def freeze_preclosure_shadows(job_no: Any) -> int:
    """收口瞬间冻结该键下所有未带正式标记的历史展档行为影子留痕。

    由收口动作（专用收口写口或状态流转到收口态）调用，保证“收口后未收口意图
    不得再点亮展档”，其挂靠校验边也永远亮红灯。
    """
    key = _norm(job_no)
    if not key:
        return 0
    with connect() as conn:
        cur = conn.execute(
            "UPDATE archive_expand SET ledger_state=? WHERE job_no=? AND COALESCE(ledger_state,'')=''",
            (SHADOW_LEDGER, key),
        )
        conn.commit()
        return int(cur.rowcount or 0)


def _checksum_lamp(chk: dict[str, Any], arc_by_no: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """校验排队单行的灯态。绿灯（可核验齐套）必须链路正式且摘要匹配。"""
    arc_no = _norm(chk.get("arc_no"))
    arc = arc_by_no.get(arc_no)
    stored_status = _norm(chk.get("status"))
    stored_done = stored_status in CHECKSUM_DONE_STATUSES
    if arc is None:
        return {
            "lamp": "red", "lamp_text": "核验红灯·挂靠展档缺失",
            "kit_ready": False, "chain_locked": True, "fake_green": stored_done,
            "reason": f"校验行 {chk.get('chk_no')} 挂靠的展档 {arc_no} 不存在，对账断裂",
        }
    ledger = arc.get("_ledger", SHADOW_LEDGER)
    if ledger == ORPHAN_LEDGER:
        return {
            "lamp": "red", "lamp_text": "核验红灯·膨胀主档缺失",
            "kit_ready": False, "chain_locked": True, "fake_green": stored_done,
            "reason": f"挂靠展档 {arc_no} 的膨胀主档缺失，不得进入可核验齐套",
        }
    if ledger == SHADOW_LEDGER:
        why_fake = "；该行存储态却呈完成态，属对账刷出的假绿，已纠正为红灯" if stored_done else ""
        return {
            "lamp": "red", "lamp_text": "核验红灯·收口锁未过",
            "kit_ready": False, "chain_locked": True, "fake_green": stored_done,
            "reason": f"挂靠展档 {arc_no} 是膨胀流未收口的影子展档，收口锁未过，禁止标可核验齐套{why_fake}",
        }
    match = _hash_match(chk.get("expect_hex"), chk.get("got_hex"))
    if match is False:
        return {
            "lamp": "red", "lamp_text": "核验红灯·摘要不匹配",
            "kit_ready": False, "chain_locked": False, "fake_green": False,
            "reason": f"挂靠展档 {arc_no} 已收口，但期望摘要与实测摘要不一致",
        }
    if match is None:
        return {
            "lamp": "amber", "lamp_text": "核验黄灯·预占待验",
            "kit_ready": False, "chain_locked": False, "fake_green": stored_done,
            "reason": f"挂靠展档 {arc_no} 已收口，校验预占边尚待实测摘要，未齐套",
        }
    return {
        "lamp": "green", "lamp_text": "可核验齐套",
        "kit_ready": True, "chain_locked": False, "fake_green": False,
        "reason": f"挂靠展档 {arc_no} 收口正式且摘要一致，可核验齐套",
    }


def lock_board() -> list[dict[str, Any]]:
    """按业务键（job_no）汇总三面现状，返回每个键唯一的现行页态。"""
    with connect() as conn:
        jobs = [dict(r) for r in conn.execute("SELECT * FROM inflate_job ORDER BY id")]
        arcs = [dict(r) for r in conn.execute("SELECT * FROM archive_expand ORDER BY id")]
        chks = [dict(r) for r in conn.execute("SELECT * FROM checksum_verify ORDER BY id")]
        claims = {r["job_no"]: dict(r) for r in conn.execute("SELECT * FROM expand_claim")}

    jobs_by_key: dict[str, list[dict[str, Any]]] = {}
    for j in jobs:
        jobs_by_key.setdefault(_norm(j.get("job_no")), []).append(j)
    latest_status: dict[str, str] = {}
    job_exists: set[str] = set()
    for key, rows in jobs_by_key.items():
        job_exists.add(key)
        latest_status[key] = _norm(rows[-1].get("status"))

    arcs_by_job: dict[str, list[dict[str, Any]]] = {}
    arc_by_no: dict[str, dict[str, Any]] = {}
    for a in arcs:
        a["_ledger"] = _archive_ledger(a, latest_status, job_exists)
        arcs_by_job.setdefault(_norm(a.get("job_no")), []).append(a)
        arc_by_no[_norm(a.get("arc_no"))] = a

    chks_by_arc: dict[str, list[dict[str, Any]]] = {}
    queue: list[dict[str, Any]] = []
    for c in chks:
        lamp = _checksum_lamp(c, arc_by_no)
        view = dict(c)
        view.update(lamp)
        queue.append(view)
        chks_by_arc.setdefault(_norm(c.get("arc_no")), []).append(view)

    keys: list[str] = sorted(set(jobs_by_key) | set(arcs_by_job), key=lambda k: (k == "", k))
    board: list[dict[str, Any]] = []
    for key in keys:
        job_rows = jobs_by_key.get(key, [])
        master = job_rows[-1] if job_rows else None
        status = latest_status.get(key) or ""
        closed = inflate_is_closed(status)
        claim = claims.get(key)
        key_arcs = arcs_by_job.get(key, [])
        arc_views = []
        for a in key_arcs:
            edges = chks_by_arc.get(_norm(a.get("arc_no")), [])
            arc_views.append({
                "id": a.get("id"),
                "arc_no": a.get("arc_no"),
                "job_no": key,
                "status": a.get("status"),
                "inner_count": a.get("inner_count"),
                "depth": a.get("depth"),
                "note": a.get("note"),
                "created_at": a.get("created_at"),
                "ledger": a.get("_ledger"),
                "formal": a.get("_ledger") in (FORMAL_LEDGER, LEGACY_FORMAL_LEDGER),
                "shadow": a.get("_ledger") == SHADOW_LEDGER,
                "edges": [
                    {
                        "id": e.get("id"), "chk_no": e.get("chk_no"),
                        "arc_no": e.get("arc_no"), "status": e.get("status"),
                        "algo": e.get("algo"), "lamp": e.get("lamp"),
                        "lamp_text": e.get("lamp_text"), "kit_ready": e.get("kit_ready"),
                        "fake_green": bool(e.get("fake_green")),
                        "reason": e.get("reason"),
                    } for e in edges
                ],
            })
        edge_views = [e for a in arc_views for e in a["edges"]]

        if master is None:
            state = MISSING
            reject_reason = f"展档边挂靠的膨胀单号 {key} 在解压主档中不存在，账实断裂，展档整笔拒绝"
            expandable = False
        elif not closed:
            state = LOCKED
            reject_reason = (
                f"膨胀流 {key} 尚未收口（解压列表当前状态：{status or '未知'}），"
                "收口锁未开；按现行口径展档写口整笔拒绝，内层条目不得虚增。"
                "请先在压缩解压页对该单执行「收口」；收口完成前本键展档写口保持关闭。"
            )
            expandable = False
        elif claim is not None:
            state = DONE
            reject_reason = ""
            expandable = False
        else:
            state = OPEN
            reject_reason = ""
            expandable = True

        board.append({
            "job_no": key,
            "state": state,
            "lock_label": "收口锁" if state in (LOCKED, MISSING) else ("收口已开" if closed else "收口锁"),
            "closed": closed,
            "inflate_status": status,
            "master_id": master.get("id") if master else None,
            "master": dict(master) if master else None,
            "expandable": expandable,
            "current_badge": {
                LOCKED: "未收口·收口锁",
                MISSING: "主档缺失·收口锁",
                OPEN: "已收口·可展档",
                DONE: "已展档·现行态",
            }[state],
            "reject_reason": reject_reason,
            "claim": claim,
            "archives": arc_views,
            "edges": edge_views,
            "shadow_count": sum(1 for a in arc_views if a["shadow"]),
            "formal_count": sum(1 for a in arc_views if a["formal"]),
            "red_edge_count": sum(1 for e in edge_views if e["lamp"] == "red"),
            "green_edge_count": sum(1 for e in edge_views if e["lamp"] == "green"),
        })
    return board


def key_state(job_no: str) -> dict[str, Any] | None:
    key = _norm(job_no)
    for item in lock_board():
        if item["job_no"] == key:
            return item
    return None


def checksum_queue() -> list[dict[str, Any]]:
    """校验排队对账视图：每行带独立灯态，不依赖归档列表筛选。"""
    board = lock_board()
    ledger_by_arc: dict[str, str] = {}
    for key in board:
        for a in key["archives"]:
            ledger_by_arc[_norm(a["arc_no"])] = a["ledger"]
    with connect() as conn:
        chks = [dict(r) for r in conn.execute("SELECT * FROM checksum_verify ORDER BY id DESC")]
        arcs = {_norm(r["arc_no"]): dict(r) for r in conn.execute("SELECT * FROM archive_expand")}
    out: list[dict[str, Any]] = []
    for c in chks:
        arc_no = _norm(c.get("arc_no"))
        arc = arcs.get(arc_no)
        if arc is not None:
            arc["_ledger"] = ledger_by_arc.get(arc_no, SHADOW_LEDGER)
        view = dict(c)
        view.update(_checksum_lamp(c, {arc_no: arc} if arc is not None else {}))
        view.setdefault("job_no", (arc or {}).get("job_no"))
        out.append(view)
    return out


def reconcile() -> dict[str, Any]:
    """三面账实对账：主档 / 展档边 / 校验预占边逐键勾稽。"""
    board = lock_board()
    with connect() as conn:
        counts = {
            "inflate_masters": conn.execute("SELECT COUNT(*) AS c FROM inflate_job").fetchone()["c"],
            "expand_rows": conn.execute("SELECT COUNT(*) AS c FROM archive_expand").fetchone()["c"],
            "checksum_edges": conn.execute("SELECT COUNT(*) AS c FROM checksum_verify").fetchone()["c"],
            "claims": conn.execute("SELECT COUNT(*) AS c FROM expand_claim").fetchone()["c"],
        }
    keys_three_way = []
    broken_links: list[dict[str, Any]] = []
    false_greens: list[dict[str, Any]] = []
    shadow_expands = 0
    formal_expands = 0
    green_edges = 0
    red_edges = 0
    amber_edges = 0
    for k in board:
        if k["state"] == MISSING:
            broken_links.append({"kind": "展档边无主档", "job_no": k["job_no"], "detail": k["reject_reason"]})
        for a in k["archives"]:
            if a["ledger"] == ORPHAN_LEDGER:
                broken_links.append({"kind": "展档边挂靠缺失主档", "arc_no": a["arc_no"], "job_no": k["job_no"]})
            if a["shadow"]:
                shadow_expands += 1
            if a["formal"]:
                formal_expands += 1
            for e in a["edges"]:
                if e["lamp"] == "green":
                    green_edges += 1
                elif e["lamp"] == "red":
                    red_edges += 1
                else:
                    amber_edges += 1
                if e.get("fake_green"):
                    false_greens.append({
                        "chk_no": e["chk_no"], "arc_no": e["arc_no"], "job_no": k["job_no"],
                        "reason": e["reason"],
                    })
        for e in k["edges"]:
            if e["lamp"] == "red" and "不存在" in e.get("reason", ""):
                broken_links.append({"kind": "校验边挂靠展档缺失", "chk_no": e["chk_no"], "arc_no": e["arc_no"]})
        keys_three_way.append({
            "job_no": k["job_no"],
            "state": k["state"],
            "inflate_status": k["inflate_status"],
            "master_rows": len(k["master"] and [k["master"]] or []),
            "expand_rows": len(k["archives"]),
            "formal_expands": k["formal_count"],
            "shadow_expands": k["shadow_count"],
            "checksum_edges": len(k["edges"]),
            "green_edges": k["green_edge_count"],
            "red_edges": k["red_edge_count"],
            "claim_arc": (k["claim"] or {}).get("arc_no") if k["claim"] else None,
        })
    # 勾稽恒等式：每条展档边要么落在正式键，要么被显式计为影子/孤儿；
    # 每个 claim 必须同键有且仅有一笔现行展档主行（事务同立）。
    claim_tie_ok = True
    for k in board:
        if k["claim"] is not None:
            claim_arc = _norm(k["claim"].get("arc_no"))
            if not any(_norm(a["arc_no"]) == claim_arc and a["formal"] for a in k["archives"]):
                claim_tie_ok = False
                broken_links.append({"kind": "占位与主行撕裂", "job_no": k["job_no"], "arc_no": claim_arc})
    consistent = not broken_links and claim_tie_ok
    return {
        "generated_at": now_iso(),
        "counts": counts,
        "keys": keys_three_way,
        "shadow_expands": shadow_expands,
        "formal_expands": formal_expands,
        "queue_lamps": {"green": green_edges, "red": red_edges, "amber": amber_edges},
        "false_greens": false_greens,
        "broken_links": broken_links,
        "claim_tie_ok": claim_tie_ok,
        "consistent": consistent,
        "verdict": "账实一致：影子展档已单独留痕，未当正式" if consistent
        else "对账不平：存在断链/撕裂，页面对账必须报红",
        "rule": "未收口影子展档不得当正式；可核验齐套绿灯以收口锁通过为前提",
    }


# ---- 写口：收口动作 + 展档事务 --------------------------------------------------

def seal_job(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    """对膨胀流执行「收口」：把现行主档状态置为 ``已封``（幂等）。"""
    job_no = _norm(payload.get("job_no"))
    job_id = payload.get("id") or payload.get("job_id")
    actor = actor or "system"
    ts = now_iso()
    with connect() as conn:
        if job_id not in (None, ""):
            row = conn.execute("SELECT * FROM inflate_job WHERE id=?", (int(job_id),)).fetchone()
        elif job_no:
            row = conn.execute("SELECT * FROM inflate_job WHERE job_no=? ORDER BY id DESC LIMIT 1", (job_no,)).fetchone()
        else:
            raise ChainLockError("收口失败：job_no 或 id 不能为空", code="BAD_REQUEST", http_status=400)
        if row is None:
            raise InflateMissing(job_no or f"id={job_id}")
        job_no = _norm(row["job_no"])
        old_status = _norm(row["status"])
        if inflate_is_closed(old_status):
            frozen = freeze_preclosure_shadows(job_no)
            return {"item": dict(row), "sealed": False, "job_no": job_no, "frozen_shadows": frozen,
                    "message": f"膨胀流 {job_no} 已是收口态（{old_status}），无需重复收口"}
        conn.execute("UPDATE inflate_job SET status=?, updated_at=? WHERE id=?",
                     (SEALED_STATUS, ts, row["id"]))
        # 同事务冻结收口前已立的历史展档主行（影子意图不得追认）。
        cur_freeze = conn.execute(
            "UPDATE archive_expand SET ledger_state=? WHERE job_no=? AND COALESCE(ledger_state,'')=''",
            (SHADOW_LEDGER, job_no),
        )
        frozen = int(cur_freeze.rowcount or 0)
        conn.commit()
        new_row = conn.execute("SELECT * FROM inflate_job WHERE id=?", (row["id"],)).fetchone()
    audit("inflate_job", int(row["id"]), "seal",
          f"{old_status} -> {SEALED_STATUS}（INF-OPEN 收口锁开，冻结影子展档 {frozen} 行）", actor)
    return {"item": dict(new_row), "sealed": True, "job_no": job_no, "frozen_shadows": frozen,
            "message": f"膨胀流 {job_no} 已收口（{old_status} -> {SEALED_STATUS}），本键转为可展档现行态；"
                       f"收口前 {frozen} 行历史展档冻结为影子留痕"}


def guard_expand_allowed(job_no: Any) -> dict[str, Any]:
    """只读守卫：供通用展档写口（``archives_svc.create_item``）复用。

    未收口/主档缺失即抛 :class:`ChainLockError`；通过则返回该键台账。
    """
    key = _norm(job_no)
    if not key:
        raise ChainLockError("展档被拒：job_no（膨胀单号）不能为空", code="BAD_REQUEST", http_status=400)
    state = key_state(key)
    if state is None:
        raise InflateMissing(key)
    if state["state"] == LOCKED:
        raise InflateNotClosed(key, state["inflate_status"] or "未知", state["reject_reason"])
    if state["state"] == MISSING:
        raise InflateMissing(key)
    return state


def request_expand(payload: dict[str, Any], actor: str, route: str = "") -> dict[str, Any]:
    """展档写口（归档详情路 / 解压列表路共用）：串行 + 单事务整笔受理。

    成功返回 ``archive`` 主行、``edge`` 校验预占边、``claim`` 占位与 ``key_state``；
    任何拒绝都不产生主行/边/占位。
    """
    payload = dict(payload or {})
    job_no = _norm(payload.get("job_no"))
    if not job_no:
        raise ChainLockError("展档被拒：job_no（膨胀单号）不能为空", code="BAD_REQUEST", http_status=400)
    arc_no = _norm(payload.get("arc_no")) or f"ARC-{job_no}-{datetime.now().strftime('%H%M%S%f')[-9:]}"
    chk_no = _norm(payload.get("chk_no")) or f"CHK-{arc_no}-RES"
    inner_count = _num(payload.get("inner_count"), 1.0)
    depth = _num(payload.get("depth"), 1.0)
    note = _norm(payload.get("note")) or "收口通过后展档受理（主行与校验预占边同事务立）"
    actor = actor or "system"

    with key_lock(job_no):
        conn = connect()
        conn.isolation_level = None  # 显式 BEGIN IMMEDIATE，保证跨线程/跨进程串行
        try:
            conn.execute("PRAGMA busy_timeout=8000")
            conn.execute("BEGIN IMMEDIATE")
            job = conn.execute(
                "SELECT * FROM inflate_job WHERE job_no=? ORDER BY id DESC LIMIT 1", (job_no,)
            ).fetchone()
            if job is None:
                raise InflateMissing(job_no)
            if not inflate_is_closed(job["status"]):
                reason = (
                    f"膨胀流 {job_no} 未收口（当前状态：{_norm(job['status']) or '未知'}），"
                    "收口锁未开，展档写口整笔拒绝；内层条目不得虚增"
                )
                raise InflateNotClosed(job_no, _norm(job["status"]), reason)
            claim = conn.execute("SELECT * FROM expand_claim WHERE job_no=?", (job_no,)).fetchone()
            if claim is not None:
                raise ExpandConflict(job_no, _norm(claim["arc_no"]))
            ts = now_iso()
            try:
                cur = conn.execute(
                    "INSERT INTO archive_expand(arc_no,job_no,inner_count,depth,status,note,actor,"
                    "created_at,updated_at,ledger_state) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (arc_no, job_no, inner_count, depth, EXPAND_ACCEPTED_STATUS, note, actor, ts, ts,
                     FORMAL_LEDGER),
                )
                arc_id = int(cur.lastrowid)
                cur2 = conn.execute(
                    "INSERT INTO checksum_verify(chk_no,arc_no,algo,expect_hex,got_hex,status,note,actor,"
                    "created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (chk_no, arc_no, "sha256", "", "", EDGE_RESERVED_STATUS,
                     "展档挂靠预占边：与展档主行同事务立，待实测摘要", actor, ts, ts),
                )
                chk_id = int(cur2.lastrowid)
                conn.execute(
                    "INSERT INTO expand_claim(job_no,arc_no,chk_no,arc_id,chk_id,actor,created_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (job_no, arc_no, chk_no, arc_id, chk_id, actor, ts),
                )
                conn.execute("COMMIT")
            except sqlite3.IntegrityError as exc:
                # 跨进程竞态下主键占位冲突：后到者整笔拒绝
                raise ExpandConflict(job_no, arc_no) from exc
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()

    audit("archive_expand", arc_id, "expand-accept",
          f"展档受理 job={job_no} arc={arc_no} chk={chk_no} route={route or 'default'}", actor)
    audit("checksum_verify", chk_id, "reserve-edge", f"展档挂靠校验预占边 chk={chk_no}", actor)

    with connect() as conn2:
        archive = dict(conn2.execute("SELECT * FROM archive_expand WHERE id=?", (arc_id,)).fetchone())
        edge = dict(conn2.execute("SELECT * FROM checksum_verify WHERE id=?", (chk_id,)).fetchone())
        claim_row = dict(conn2.execute("SELECT * FROM expand_claim WHERE job_no=?", (job_no,)).fetchone())
    return {
        "ok": True,
        "route": route,
        "archive": archive,
        "edge": edge,
        "claim": claim_row,
        "key_state": key_state(job_no),
        "message": f"展档整笔受理：{arc_no}（主行）+ {chk_no}（校验预占边）同事务立；{job_no} 现行态=已展档",
    }
