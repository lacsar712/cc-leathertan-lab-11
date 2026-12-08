# -*- coding: utf-8 -*-
"""越级开鼓闸 · 皮革鞣制台。

甲：越级同事务拒鼓（不登记转鼓，仅台账留痕）。
乙：越级心愿写旁路账册，并物化影子草稿跨段条；主转鼓不动。
   皮核准且浸酸收口后，复鞣改绑合法槽血缘，越级条转只读归档。
禁止无灰无酸血缘读轨。
"""
from __future__ import annotations

import sqlite3
from typing import Any

from db import connect, now_iso

MODES = ("甲", "乙")
APPROVED_HIDE = {"正式", "已完成", "已封", "已签发"}
CLOSED_STAGE = {"已完成", "正式", "已封", "已签发"}
DRAFT_HIDE = {"草稿", "失败"}


def _stage_closure(conn: sqlite3.Connection, table: str, hide_lot: str) -> list[str]:
    rows = conn.execute(f"SELECT status FROM {table} WHERE hide_lot=?", (hide_lot,)).fetchall()
    return [str(r["status"]) for r in rows]


def lineage(hide_lot: str, conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    """只读血缘：灰槽与酸槽是否收口，草稿皮禁读轨。"""
    hide_lot = (hide_lot or "").strip()

    def _build(c: sqlite3.Connection) -> dict[str, Any]:
        hide = c.execute("SELECT * FROM raw_hide WHERE hide_lot=? ORDER BY id DESC LIMIT 1", (hide_lot,)).fetchone()
        limes = _stage_closure(c, "lime_unhair", hide_lot)
        pickles = _stage_closure(c, "pickle_bath", hide_lot)
        lime_ok = any(s in CLOSED_STAGE for s in limes)
        pickle_ok = any(s in CLOSED_STAGE for s in pickles)
        hide_status = str(hide["status"]) if hide else ""
        missing = []
        if not lime_ok:
            missing.append("浸灰脱毛")
        if not pickle_ok:
            missing.append("软化浸酸")
        ok = bool(hide) and hide_status not in DRAFT_HIDE and lime_ok and pickle_ok
        gap = ""
        if not ok:
            miss = "、".join(missing) if missing else "生皮核准"
            gap = f"缺段警告：缺 {miss}，酸槽未收口，禁跨段开鼓"
        return {
            "hide_lot": hide_lot,
            "hide_exists": bool(hide),
            "hide_status": hide_status,
            "lime_closed": lime_ok,
            "pickle_closed": pickle_ok,
            "ok": ok,
            "gap_warning": gap,
        }

    if conn is not None:
        return _build(conn)
    with connect() as c:
        return _build(c)


def slurry_closed(hide_lot: str) -> dict[str, Any]:
    """仅看灰槽、酸槽是否收口（供皮核准前置，避免与皮状态互相等待）。"""
    hide_lot = (hide_lot or "").strip()
    with connect() as conn:
        limes = _stage_closure(conn, "lime_unhair", hide_lot)
        pickles = _stage_closure(conn, "pickle_bath", hide_lot)
    lime_ok = any(s in CLOSED_STAGE for s in limes)
    pickle_ok = any(s in CLOSED_STAGE for s in pickles)
    missing = []
    if not lime_ok:
        missing.append("浸灰脱毛")
    if not pickle_ok:
        missing.append("软化浸酸")
    return {
        "hide_lot": hide_lot,
        "lime_closed": lime_ok,
        "pickle_closed": pickle_ok,
        "ok": lime_ok and pickle_ok,
        "gap_warning": ("" if (lime_ok and pickle_ok) else f"缺段警告：缺 {'、'.join(missing)}，酸槽未收口"),
    }


def _append_reason(conn: sqlite3.Connection, hide_lot: str, reason: str) -> None:
    if not reason:
        return
    row = conn.execute("SELECT note FROM raw_hide WHERE hide_lot=? ORDER BY id DESC LIMIT 1", (hide_lot,)).fetchone()
    if not row:
        return
    old = str(row["note"] or "")
    merged = (old + " | " + reason).strip(" |") if old else reason
    conn.execute(
        "UPDATE raw_hide SET note=?, updated_at=? WHERE hide_lot=?",
        (merged, now_iso(), hide_lot),
    )


def _ledger(conn: sqlite3.Connection, hide_lot: str) -> dict | None:
    r = conn.execute("SELECT * FROM escalation_ledger WHERE hide_lot=?", (hide_lot,)).fetchone()
    return dict(r) if r else None


def claim_escalation(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    """越级开鼓统一入口。返回影子条（乙）或抛出 ValueError（甲/参数错）。"""
    hide_lot = str(payload.get("hide_lot") or "").strip()
    drum_no = str(payload.get("drum_no") or "").strip()
    reason = str(payload.get("escalate_reason") or payload.get("note") or "").strip()
    lin = lineage(hide_lot)
    if not lin["hide_exists"]:
        raise ValueError(f"hide_lot不存在：{hide_lot}")

    has_esc = "escalation_mode" in payload or "escalate_reason" in payload
    if not has_esc:
        raise ValueError(f"禁跨段开鼓：{lin['gap_warning']}")
    mode = str(payload.get("escalation_mode") or "").strip()
    if mode not in MODES:
        raise ValueError("越级开鼓须择定工程形态：甲（同事务拒鼓）或乙（影子旁路账册）")

    if mode == "甲":
        # 同事务：写台账 + 收皮卡由头，绝不登记转鼓
        try:
            with connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                if _ledger(conn, hide_lot) is None:
                    conn.execute(
                        "INSERT INTO escalation_ledger(hide_lot, drum_no, mode, state, reason, actor, created_at, updated_at) "
                        "VALUES (?,?,?,?,?,?,?,?)",
                        (hide_lot, drum_no, "甲", "rejected", reason, actor, now_iso(), now_iso()),
                    )
                _append_reason(conn, hide_lot, reason)
        except sqlite3.IntegrityError:
            pass
        raise ValueError(f"越级同事务拒鼓：{lin['gap_warning']}")

    # 乙：旁路账册 + 影子跨段条，同事务物化；主转鼓不动
    try:
        with connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = _ledger(conn, hide_lot)
            if existing is not None:
                raise ValueError("同一草稿皮越级开鼓仅单笔：已存在越级工单，不得抢号")
            conn.execute(
                "INSERT INTO escalation_ledger(hide_lot, drum_no, mode, state, reason, actor, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (hide_lot, drum_no, "乙", "shadow", reason, actor, now_iso(), now_iso()),
            )
            for stage, ref in (("lime", "LIME-SHADOW"), ("pickle", "PICK-SHADOW")):
                conn.execute(
                    "INSERT OR IGNORE INTO shadow_entry(hide_lot, drum_no, stage, ref_no, state, read_only, note, created_at, updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (hide_lot, drum_no, stage, ref, "shadow", 1, "影子草稿跨段条", now_iso(), now_iso()),
                )
            _append_reason(conn, hide_lot, reason)
    except sqlite3.IntegrityError:
        raise ValueError("同一草稿皮越级开鼓仅单笔：并发抢号被拒")

    return {
        "drum_no": drum_no,
        "hide_lot": hide_lot,
        "chrome_pct": payload.get("chrome_pct"),
        "status": payload.get("status") or "待开",
        "note": payload.get("note") or "",
        "actor": actor,
        "shadow": True,
        "gap_warning": lin["gap_warning"],
    }


def lime_gap(hide_lot: str) -> str:
    """浸灰脱毛编排：皮不存在则断槽。"""
    with connect() as conn:
        hide = conn.execute("SELECT id FROM raw_hide WHERE hide_lot=? LIMIT 1", (hide_lot,)).fetchone()
    return "" if hide else "缺段警告：生皮点收无此皮，浸灰无落点"


def pickle_gap(hide_lot: str) -> tuple[bool, str]:
    """软化浸酸编排：灰槽未收口不得进酸。"""
    sl = slurry_closed(hide_lot)
    with connect() as conn:
        hide = conn.execute("SELECT id FROM raw_hide WHERE hide_lot=? LIMIT 1", (hide_lot,)).fetchone()
    if not hide:
        return False, "缺段警告：生皮点收无此皮，浸酸无落点"
    if not sl["lime_closed"]:
        return False, "缺段警告：浸灰脱毛未收口，禁整体跳过浸灰直接浸酸"
    return True, ""


def hide_of_drum(drum_no: str) -> str | None:
    with connect() as conn:
        d = conn.execute("SELECT hide_lot FROM tan_drum WHERE drum_no=? ORDER BY id DESC LIMIT 1", (drum_no,)).fetchone()
        if d:
            return str(d["hide_lot"])
        s = conn.execute("SELECT hide_lot FROM shadow_entry WHERE drum_no=? ORDER BY id LIMIT 1", (drum_no,)).fetchone()
    return str(s["hide_lot"]) if s else None


def shadow_drum_of(drum_no: str) -> bool:
    with connect() as conn:
        s = conn.execute(
            "SELECT id FROM shadow_entry WHERE drum_no=? AND state IN ('shadow','archived')", (drum_no,)
        ).fetchone()
    return bool(s)


def shadow_drum(hide_lot: str) -> dict | None:
    with connect() as conn:
        r = conn.execute(
            "SELECT * FROM shadow_entry WHERE hide_lot=? AND state IN ('shadow','archived') ORDER BY id LIMIT 1",
            (hide_lot,),
        ).fetchone()
        if not r:
            r = conn.execute("SELECT * FROM escalation_ledger WHERE hide_lot=?", (hide_lot,)).fetchone()
    return dict(r) if r else None


def drum_gap(drum_no: str, hide_lot: str) -> tuple[bool, str]:
    """转鼓血缘：合法灰酸血缘为绿；影子/缺段为红。"""
    with connect() as conn:
        sh = conn.execute("SELECT * FROM shadow_entry WHERE drum_no=? AND state='shadow'", (drum_no,)).fetchone()
    if sh:
        lin = lineage(hide_lot)
        return False, "缺段警告：影子跨段条，灰度酸度未收口，禁跨段开鼓"
    lin = lineage(hide_lot)
    if not lin["ok"]:
        return False, lin["gap_warning"]
    return True, ""


def rebind_allowed(drum_no: str) -> dict[str, Any]:
    """乙形态改绑前置：皮核准 + 酸槽收口 + 存在合法槽血缘。"""
    with connect() as conn:
        led = conn.execute("SELECT * FROM escalation_ledger WHERE drum_no=? AND mode='乙'", (drum_no,)).fetchone()
        sh = conn.execute("SELECT * FROM shadow_entry WHERE drum_no=? ORDER BY id LIMIT 1", (drum_no,)).fetchone()
    if not led:
        return {"ok": False, "reason": "不存在乙形态越级工单，无处改绑"}
    hide_lot = str(led["hide_lot"])
    lin = lineage(hide_lot)
    if lin["hide_status"] not in APPROVED_HIDE:
        return {"ok": False, "reason": f"皮未核准（当前 {lin['hide_status']}），不可复鞣改绑"}
    if not lin["pickle_closed"] or not lin["lime_closed"]:
        return {"ok": False, "reason": f"酸槽未收口：{lin['gap_warning']}"}
    return {"ok": True, "hide_lot": hide_lot, "drum_no": drum_no, "shadow_ref": sh["ref_no"] if sh else None}


def archive_escalation(drum_no: str) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE escalation_ledger SET state='archived', updated_at=? WHERE drum_no=? AND mode='乙'",
            (now_iso(), drum_no),
        )
        conn.execute(
            "UPDATE shadow_entry SET state='archived', read_only=1, updated_at=? WHERE drum_no=?",
            (now_iso(), drum_no),
        )


def escalation_entries(hide_lot: str) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM shadow_entry WHERE hide_lot=? ORDER BY id", (hide_lot,)
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["read_only"] = bool(d.get("read_only"))
        out.append(d)
    return out


def reconcile(hide_lot: str) -> dict[str, Any]:
    """越级闸账册与影子跨段条跨表双写联查对账。"""
    with connect() as conn:
        led = conn.execute("SELECT COUNT(*) AS c FROM escalation_ledger WHERE hide_lot=?", (hide_lot,)).fetchone()["c"]
        ent = conn.execute("SELECT COUNT(*) AS c FROM shadow_entry WHERE hide_lot=?", (hide_lot,)).fetchone()["c"]
        st = conn.execute("SELECT state FROM escalation_ledger WHERE hide_lot=?", (hide_lot,)).fetchone()
    state = str(st["state"]) if st else ""
    ok = (led == 0 and ent == 0) or (led == 1 and ent == 2)
    return {"hide_lot": hide_lot, "ledger": led, "entries": ent, "state": state, "ok": ok}
