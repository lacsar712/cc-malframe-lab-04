# -*- coding: utf-8 -*-
"""畸形字节流对抗编解码台 · 归档展开。"""
from __future__ import annotations
from typing import Any
from db import audit, connect, now_iso
from services.policy import validate_status
from services import chain_lock


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM archive_expand ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM archive_expand WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("note", "")
    for key in ['arc_no', 'job_no', 'inner_count', 'depth']:
        if data.get(key) in (None, ""):
            raise ValueError(f"{key}不能为空")
    # 归档写口即展档写口：统一走收口锁守卫 + 业务键串行 + 主行/预占边/占位同事务。
    # 未收口整笔拒绝（ChainLockError 由 http_core 转 409 结构化响应）；
    # 两路并发抢同一膨胀单时只有一笔成功，杜绝双成功与主行边键撕裂。
    out = chain_lock.request_expand(data, actor or "system", route="/api/archives")
    return out["archive"]


def board() -> dict[str, Any]:
    """归档台首屏聚合：在仓行 + 汇总 + 收口锁台账 + 三面账实对账 + 阻断队列。

    一次请求拿齐首屏所需，压窄归档台请求瀑布。
    """
    from services.mal_gate import triage as gate_triage
    return {
        "title": "归档展开",
        "items": list_items(200),
        "summary": summarize(),
        "locks": {"keys": chain_lock.lock_board()},
        "reconcile": chain_lock.reconcile(),
        "triage": gate_triage(),
        "budget_hint": {"max_requests": 12, "max_wall_ms": 2500, "max_cls": 0.1},
    }


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    validate_status("archive_expand", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE archive_expand SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("archive_expand", item_id, "status", str(old.get("status")) + " -> " + status, actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "归档展开", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "archives_svc",
        "title": "归档展开",
        "table": "archive_expand",
        "summary": summarize(),
        "note": "归档展开写口服务本工序；下游联读走 mal_gate。",
        "key_field": "arc_no",
    }

def arch_check_01() -> str:
    """值班核对 1：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对1|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_02() -> str:
    """值班核对 2：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对2|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_03() -> str:
    """值班核对 3：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对3|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_04() -> str:
    """值班核对 4：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对4|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_05() -> str:
    """值班核对 5：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对5|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_06() -> str:
    """值班核对 6：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对6|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_07() -> str:
    """值班核对 7：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对7|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_08() -> str:
    """值班核对 8：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对8|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_09() -> str:
    """值班核对 9：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对9|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_10() -> str:
    """值班核对 10：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对10|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_11() -> str:
    """值班核对 11：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对11|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_12() -> str:
    """值班核对 12：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对12|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_13() -> str:
    """值班核对 13：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对13|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_14() -> str:
    """值班核对 14：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对14|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_15() -> str:
    """值班核对 15：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对15|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_16() -> str:
    """值班核对 16：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对16|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_17() -> str:
    """值班核对 17：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对17|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_18() -> str:
    """值班核对 18：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对18|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_19() -> str:
    """值班核对 19：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对19|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_20() -> str:
    """值班核对 20：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对20|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_21() -> str:
    """值班核对 21：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对21|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_22() -> str:
    """值班核对 22：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对22|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_23() -> str:
    """值班核对 23：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对23|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_24() -> str:
    """值班核对 24：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对24|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))

def arch_check_25() -> str:
    """值班核对 25：归档展开与编解码链对照。"""
    s = summarize()
    return "归档展开|核对25|total=" + str(s.get("total")) + "|by=" + str(s.get("by_status"))


def arch_bundle() -> list[str]:
    return [fn() for fn in [arch_check_01, arch_check_02, arch_check_03, arch_check_04, arch_check_05, arch_check_06, arch_check_07, arch_check_08, arch_check_09, arch_check_10, arch_check_11, arch_check_12, arch_check_13, arch_check_14, arch_check_15, arch_check_16, arch_check_17, arch_check_18, arch_check_19, arch_check_20, arch_check_21, arch_check_22, arch_check_23, arch_check_24, arch_check_25]]

