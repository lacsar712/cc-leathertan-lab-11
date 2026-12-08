# -*- coding: utf-8 -*-
"""lt11 甲：越级同事务拒鼓——鼓不得登记、皮仍草稿、鼓次零增、由头入收皮卡。"""
from __future__ import annotations


def _payload(**kw):
    p = {
        "drum_no": "DRUM-ESC-A",
        "hide_lot": "HIDE-01",
        "chrome_pct": 3.0,
        "status": "待开",
        "note": "",
        "escalation_mode": "甲",
        "escalate_reason": "学徒赶产越级开鼓",
    }
    p.update(kw)
    return p


def test_a_drum_must_not_register_while_hide_draft(http, q):
    st, data = http("POST", "/api/drums", _payload())
    assert st == 400, data
    assert "越级同事务拒鼓" in (data.get("error") or ""), data
    assert q("SELECT * FROM tan_drum WHERE hide_lot='HIDE-01'") == []
    hides = q("SELECT * FROM raw_hide WHERE hide_lot='HIDE-01'")
    assert hides and hides[0]["status"] == "草稿"


def test_a_drum_without_lineage_blocks_cross_stage(http, q):
    # 不带越级工单的普通开鼓：草稿皮缺灰酸血缘，直接禁跨段开鼓
    st, data = http(
        "POST",
        "/api/drums",
        {"drum_no": "DRUM-PLAIN", "hide_lot": "HIDE-01", "chrome_pct": 3.0, "status": "待开", "note": ""},
    )
    assert st == 400, data
    assert "禁跨段开鼓" in (data.get("error") or ""), data
    assert q("SELECT * FROM tan_drum WHERE hide_lot='HIDE-01'") == []


def test_a_escalation_requires_engineering_mode(http, q):
    st, data = http("POST", "/api/drums", _payload(escalation_mode="", drum_no="DRUM-NOMODE"))
    assert st == 400, data
    assert "须择定工程形态" in (data.get("error") or ""), data
    assert q("SELECT * FROM tan_drum WHERE hide_lot='HIDE-01'") == []


def test_a_zero_drum_increment_and_no_shadow_chain(env, http, q):
    before = len(q("SELECT * FROM tan_drum"))
    http("POST", "/api/drums", _payload())
    assert len(q("SELECT * FROM tan_drum")) == before
    assert q("SELECT * FROM shadow_entry WHERE hide_lot='HIDE-01'") == []


def test_a_escalation_reason_written_to_hide_card(http, q):
    http("POST", "/api/drums", _payload(escalate_reason="学徒赶产越级开鼓"))
    hide = q("SELECT * FROM raw_hide WHERE hide_lot='HIDE-01'")[0]
    assert "学徒赶产越级开鼓" in (hide.get("note") or ""), hide


def test_a_two_attempts_single_supervisor_entry(http, q):
    http("POST", "/api/drums", _payload(drum_no="DRUM-ESC-A1"))
    http("POST", "/api/drums", _payload(drum_no="DRUM-ESC-A2"))
    led = q("SELECT * FROM escalation_ledger WHERE hide_lot='HIDE-01'")
    assert len(led) == 1, led
    assert led[0]["mode"] == "甲"
    assert led[0]["state"] == "rejected"


def test_a_hides_ledger_shows_gap_and_drum_badge_off(http):
    st, data = http("GET", "/api/hides")
    assert st == 200
    row = next(r for r in data["items"] if r["hide_lot"] == "HIDE-01")
    assert "缺段警告" in (row.get("gap_warning") or ""), row
    assert row.get("drum_badge") == "灭", row
    assert row.get("drum_open_allowed") is False, row


def test_a_drum_pool_flags_legacy_cross_stage(env, q):
    from db import connect, now_iso

    with connect() as conn:
        conn.execute(
            "INSERT INTO tan_drum(drum_no, hide_lot, chrome_pct, status, note, actor, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            ("DRUM-LEGACY", "HIDE-01", 3.0, "待开", "legacy", "seeder", now_iso(), now_iso()),
        )
        conn.commit()
    from services import drums_svc

    rows = drums_svc.list_items()
    row = next(r for r in rows if r["drum_no"] == "DRUM-LEGACY")
    assert "缺段警告" in (row.get("gap_warning") or ""), row
    assert row.get("lineage_ok") is False, row


def test_a_forbid_lineage_read_without_lime_pickle(http):
    st, snap = http("GET", "/api/gate/snapshot?ref=HIDE-01")
    assert st == 200
    lin = snap.get("lineage") or {}
    assert lin.get("readable") is False, snap
    assert "禁止无灰无酸血缘读轨" in (lin.get("notice") or ""), snap
