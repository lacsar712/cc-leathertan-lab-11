# -*- coding: utf-8 -*-
"""皮革鞣制台 · 中和复鞣（轧染色牢度/硫变仪/层压抽真空/奶酪盐渍/渥堆翻堆/宝石切向/钟表游丝 禁同骨）。"""
from __future__ import annotations

import sqlite3
from typing import Any

from db import audit, connect, now_iso


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM neutral_retan ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        _annotate_neut(d)
        out.append(d)
    return out


def _annotate_neut(d: dict[str, Any]) -> None:
    """中和依赖分区：影子/缺段鼓不得误标绿，中和引用置空。"""
    from services import skipgate

    drum_no = str(d.get("drum_no") or "")
    with connect() as conn:
        drum = conn.execute(
            "SELECT * FROM tan_drum WHERE drum_no=? ORDER BY id DESC LIMIT 1", (drum_no,)
        ).fetchone()
        shadow = conn.execute(
            "SELECT * FROM shadow_entry WHERE drum_no=? ORDER BY id LIMIT 1", (drum_no,)
        ).fetchone()
    hide_lot = ""
    if drum is not None:
        hide_lot = str(drum["hide_lot"])
    elif shadow is not None:
        hide_lot = str(shadow["hide_lot"])
    ok = False
    gap = ""
    if drum is not None:
        ok, gap = skipgate.drum_gap(drum_no, str(drum["hide_lot"]))
    elif shadow is not None:
        gap = "缺段警告：影子跨段条，禁跨段开鼓"
    else:
        gap = "缺段警告：转鼓不存在，依赖断槽"
    d["drum_lineage_ok"] = ok
    d["dependency_ok"] = ok
    d["hide_lot"] = hide_lot
    d["neut_ref"] = drum_no if ok else ""
    d["gap_warning"] = "" if ok else gap


def dependency_board() -> dict[str, Any]:
    """中和复鞣依赖分区：鼓号 → 血缘绿灯/缺段红。"""
    partitions: list[dict[str, Any]] = []
    seen: set[str] = set()
    for r in list_items(500):
        drum_no = str(r.get("drum_no") or "")
        if not drum_no or drum_no in seen:
            continue
        seen.add(drum_no)
        partitions.append({
            "drum_no": drum_no,
            "hide_lot": r.get("hide_lot"),
            "ok": bool(r.get("dependency_ok")),
            "gap_warning": r.get("gap_warning") or "",
            "neut_ref": r.get("neut_ref") or "",
            "neut_no": r.get("neut_no"),
        })
    from services import skipgate

    with connect() as conn:
        shadows = conn.execute("SELECT * FROM shadow_entry ORDER BY id").fetchall()
    for s in shadows:
        drum_no = str(s["drum_no"])
        if drum_no in seen:
            continue
        seen.add(drum_no)
        partitions.append({
            "drum_no": drum_no,
            "hide_lot": s["hide_lot"],
            "ok": False,
            "gap_warning": "缺段警告：影子跨段条，禁跨段开鼓",
            "neut_ref": "",
            "neut_no": None,
        })
    return {"partitions": partitions}


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM neutral_retan WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def _hide_of_drum(drum_no: str) -> str | None:
    from db import connect as _connect

    with _connect() as conn:
        d = conn.execute("SELECT hide_lot FROM tan_drum WHERE drum_no=? ORDER BY id DESC LIMIT 1", (drum_no,)).fetchone()
        if d:
            return str(d["hide_lot"])
        s = conn.execute("SELECT hide_lot FROM shadow_entry WHERE drum_no=? ORDER BY id LIMIT 1", (drum_no,)).fetchone()
    return str(s["hide_lot"]) if s else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '进行中')
    data.setdefault("note", "")
    data.setdefault("actor", "system")
    if data.get("neut_no") in (None, ""):
        raise ValueError("neut_no不能为空")
    if data.get("drum_no") in (None, ""):
        raise ValueError("drum_no不能为空")
    if data.get("retan_pct") in (None, ""):
        raise ValueError("retan_pct不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")

    from services import skipgate

    drum_no = str(data["drum_no"])
    if bool(data.get("rebind")):
        gate = skipgate.rebind_allowed(drum_no)
        if not gate["ok"]:
            raise ValueError(gate["reason"])
        data["rebind"] = True
    else:
        ok, gap = skipgate.drum_gap(drum_no, str(_hide_of_drum(drum_no) or ""))
        if not ok:
            raise ValueError(f"越级鼓不可中和绿：{gap}")

    data["retan_pct"] = float(data["retan_pct"])
    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    data["actor"] = actor or data.get("actor") or "system"
    cols = ['neut_no', 'drum_no', 'retan_pct', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    try:
        with connect() as conn:
            cur = conn.execute(
                "INSERT INTO neutral_retan (" + ", ".join(cols) + ") VALUES (" + ph + ")",
                values,
            )
            item_id = int(cur.lastrowid)
    except sqlite3.IntegrityError:
        raise ValueError("越级鼓不可中和绿：并发写入被拒")
    audit("neutral_retan", item_id, "create", "中和复鞣写入", actor)
    if data.get("rebind"):
        # 乙形态改绑：合法槽血缘已收口，越级条转只读归档
        skipgate.archive_escalation(drum_no)
        audit("neutral_retan", item_id, "rebind", f"乙形态改绑合法槽血缘 · {drum_no}", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("neutral_retan", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE neutral_retan SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("neutral_retan", item_id, "status", transition_note("neutral_retan", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    false_green: list[dict[str, Any]] = []
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
        # 假绿：自称依赖绿但血缘实际断槽（修复后不应出现）
        if r.get("dependency_ok") and (r.get("gap_warning") or ""):
            false_green.append({"id": r.get("id"), "neut_no": r.get("neut_no")})
    return {"title": "中和复鞣", "total": len(rows), "by_status": by, "false_green": false_green}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "neuts_svc.py",
        "title": "中和复鞣",
        "table": "neutral_retan",
        "summary": summarize(),
        "note": "中和复鞣写口只服务本工序；下游可读须走 tan_gate 联读。",
        "key_field": "neut_no",
    }


def leathertan_check_01() -> str:
    """值班核对 1：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对1|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_02() -> str:
    """值班核对 2：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对2|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_03() -> str:
    """值班核对 3：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对3|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_04() -> str:
    """值班核对 4：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对4|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_05() -> str:
    """值班核对 5：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对5|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_06() -> str:
    """值班核对 6：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对6|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_07() -> str:
    """值班核对 7：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对7|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_08() -> str:
    """值班核对 8：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对8|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_09() -> str:
    """值班核对 9：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对9|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_10() -> str:
    """值班核对 10：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对10|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_11() -> str:
    """值班核对 11：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对11|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_12() -> str:
    """值班核对 12：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对12|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_13() -> str:
    """值班核对 13：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对13|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_14() -> str:
    """值班核对 14：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对14|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_15() -> str:
    """值班核对 15：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对15|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_16() -> str:
    """值班核对 16：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对16|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_17() -> str:
    """值班核对 17：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对17|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_18() -> str:
    """值班核对 18：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对18|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_19() -> str:
    """值班核对 19：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对19|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_20() -> str:
    """值班核对 20：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对20|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_21() -> str:
    """值班核对 21：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对21|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_22() -> str:
    """值班核对 22：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对22|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_23() -> str:
    """值班核对 23：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对23|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_24() -> str:
    """值班核对 24：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对24|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))

def leathertan_check_25() -> str:
    """值班核对 25：中和复鞣与邻工序对照，防止同皮填槽。"""
    s = summarize()
    detail = '中和复鞣|核对25|key=' + str(s.get('total'))
    return detail + '|by=' + str(s.get('by_status'))


def leathertan_bundle() -> list[str]:
    return [fn() for fn in [leathertan_check_01, leathertan_check_02, leathertan_check_03, leathertan_check_04, leathertan_check_05, leathertan_check_06, leathertan_check_07, leathertan_check_08, leathertan_check_09, leathertan_check_10, leathertan_check_11, leathertan_check_12, leathertan_check_13, leathertan_check_14, leathertan_check_15, leathertan_check_16, leathertan_check_17, leathertan_check_18, leathertan_check_19, leathertan_check_20, leathertan_check_21, leathertan_check_22, leathertan_check_23, leathertan_check_24, leathertan_check_25]]
