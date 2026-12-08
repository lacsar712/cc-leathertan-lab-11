# -*- coding: utf-8 -*-
"""lt11 乙：旁路账册 + 影子跨段条；中和依赖不得误标越级鼓为绿；核准并收酸后改绑归档。"""
from __future__ import annotations


def _esc_b(http, drum_no="DRUM-ESC-B", hide_lot="HIDE-01"):
    return http(
        "POST",
        "/api/drums",
        {
            "drum_no": drum_no,
            "hide_lot": hide_lot,
            "chrome_pct": 3.0,
            "status": "待开",
            "note": "",
            "escalation_mode": "乙",
            "escalate_reason": "影子越级",
        },
    )


def _make_legal(http, q):
    st, data = http(
        "POST",
        "/api/limes",
        {"lime_no": "LIME-OK", "hide_lot": "HIDE-01", "lime_pct": 8.0, "status": "已完成"},
    )
    assert st == 200, data
    st, data = http(
        "POST",
        "/api/pickles",
        {"pickle_no": "PICK-OK", "hide_lot": "HIDE-01", "ph": 3.5, "status": "已完成"},
    )
    assert st == 200, data
    hide_id = q("SELECT id FROM raw_hide WHERE hide_lot='HIDE-01'")[0]["id"]
    st, data = http("POST", f"/api/hides/{hide_id}/status", {"status": "正式"})
    assert st == 200, data


def test_b_shadow_wish_bypass_ledger_and_cross_stage_entries(http, q):
    st, data = _esc_b(http)
    assert st == 200, data
    led = q("SELECT * FROM escalation_ledger WHERE hide_lot='HIDE-01'")
    assert len(led) == 1, led
    assert led[0]["mode"] == "乙" and led[0]["state"] == "shadow", led
    stages = {r["stage"] for r in q("SELECT stage FROM shadow_entry WHERE hide_lot='HIDE-01'")}
    assert stages == {"lime", "pickle"}, stages
    # 主转鼓不动
    assert q("SELECT * FROM tan_drum WHERE hide_lot='HIDE-01'") == []


def test_b_neut_dependency_must_not_mark_escalation_green(http, q):
    _esc_b(http)
    from services import neuts_svc

    board = neuts_svc.dependency_board()
    part = next(p for p in board["partitions"] if p["drum_no"] == "DRUM-ESC-B")
    assert part["ok"] is False, part
    assert "缺段警告" in (part.get("gap_warning") or ""), part
    st, data = http(
        "POST",
        "/api/neuts",
        {"neut_no": "NEUT-ESC", "drum_no": "DRUM-ESC-B", "retan_pct": 2.0, "status": "进行中", "note": ""},
    )
    assert st == 400, data
    assert "越级鼓不可中和绿" in (data.get("error") or ""), data
    assert q("SELECT * FROM neutral_retan WHERE drum_no='DRUM-ESC-B'") == []


def test_b_neut_ref_empty_on_broken_dependency(env, q):
    from db import connect, now_iso

    with connect() as conn:
        conn.execute(
            "INSERT INTO tan_drum(drum_no, hide_lot, chrome_pct, status, note, actor, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            ("DRUM-LEG-B", "HIDE-01", 3.0, "待开", "legacy", "seeder", now_iso(), now_iso()),
        )
        conn.execute(
            "INSERT INTO neutral_retan(neut_no, drum_no, retan_pct, status, note, actor, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            ("NEUT-LEG-B", "DRUM-LEG-B", 2.0, "进行中", "legacy", "seeder", now_iso(), now_iso()),
        )
        conn.commit()
    from services import neuts_svc

    row = next(r for r in neuts_svc.list_items() if r["neut_no"] == "NEUT-LEG-B")
    assert row.get("neut_ref") == "", row
    assert "缺段警告" in (row.get("gap_warning") or ""), row
    assert row.get("dependency_ok") is False, row


def test_b_neut_rebind_requires_approved_hide_and_closed_acid(http, q):
    _esc_b(http)
    st, data = http(
        "POST",
        "/api/neuts",
        {"neut_no": "NEUT-REBIND", "drum_no": "DRUM-ESC-B", "retan_pct": 2.0, "status": "进行中", "rebind": True},
    )
    assert st == 400, data
    assert q("SELECT * FROM neutral_retan WHERE drum_no='DRUM-ESC-B'") == []

    _make_legal(http, q)

    st, data = http(
        "POST",
        "/api/neuts",
        {"neut_no": "NEUT-REBIND", "drum_no": "DRUM-ESC-B", "retan_pct": 2.0, "status": "进行中", "rebind": True},
    )
    assert st == 200, data
    led = q("SELECT * FROM escalation_ledger WHERE hide_lot='HIDE-01'")
    assert all(r["state"] == "archived" for r in led), led
    assert len(q("SELECT * FROM neutral_retan WHERE drum_no='DRUM-ESC-B'")) == 1


def test_b_escalation_entries_archived_read_only(http, q):
    _esc_b(http)
    _make_legal(http, q)
    http(
        "POST",
        "/api/neuts",
        {"neut_no": "NEUT-REBIND2", "drum_no": "DRUM-ESC-B", "retan_pct": 2.0, "status": "进行中", "rebind": True},
    )
    from services import skipgate

    entries = skipgate.escalation_entries("HIDE-01")
    assert entries and all(e["read_only"] is True for e in entries), entries
    assert all(e["state"] == "archived" for e in entries), entries


def test_b_dyes_forbid_shadow_binding(http):
    _esc_b(http)
    st, data = http(
        "POST",
        "/api/dyes",
        {"dye_no": "DYE-SHADOW", "drum_no": "DRUM-ESC-B", "fat_pct": 2.0, "status": "待染"},
    )
    assert st == 400, data
    assert "禁影子绑号" in (data.get("error") or ""), data


def test_b_snapshot_not_false_green_for_shadow_drum(http):
    _esc_b(http)
    st, snap = http("GET", "/api/gate/snapshot?ref=DRUM-ESC-B")
    assert st == 200
    assert (snap.get("readiness") or {}).get("ok") is False, snap
