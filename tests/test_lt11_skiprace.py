# -*- coding: utf-8 -*-
"""lt11 争用：同一草稿皮双会话越级开鼓，只允许单笔；越级闸与鼓次跨表双写联查对账。"""
from __future__ import annotations

import threading

import pytest


def _payload(drum_no="DRUM-RACE", mode="甲"):
    return {
        "drum_no": drum_no,
        "hide_lot": "HIDE-01",
        "chrome_pct": 3.0,
        "status": "待开",
        "note": "",
        "escalation_mode": mode,
        "escalate_reason": "双学徒抢同皮",
    }


def test_race_two_sessions_single_escalation(http, q):
    payload = _payload()
    results: list[int] = []
    barrier = threading.Barrier(2)
    lock = threading.Lock()

    def worker():
        barrier.wait()
        st, _data = http("POST", "/api/drums", dict(payload))
        with lock:
            results.append(st)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(q("SELECT * FROM escalation_ledger WHERE hide_lot='HIDE-01'")) == 1
    assert q("SELECT * FROM tan_drum WHERE hide_lot='HIDE-01'") == []
    # 至多一笔“已登记越级工单”响应，另一笔必须被拒
    assert results.count(200) <= 1, results
    assert any(st in (400, 409) for st in results), results


def test_race_cross_table_double_write_reconciliation(env, http, q):
    # 乙形态：账册 + 影子条 必须同事务同生；主鼓零写
    _esc_b = http(
        "POST",
        "/api/drums",
        _payload(mode="乙", drum_no="DRUM-RACE-B"),
    )
    assert _esc_b[0] == 200, _esc_b
    led = q("SELECT * FROM escalation_ledger WHERE hide_lot='HIDE-01'")
    entries = q("SELECT * FROM shadow_entry WHERE hide_lot='HIDE-01'")
    from services import skipgate

    rec = skipgate.reconcile("HIDE-01")
    assert rec["ledger"] == len(led) == 1, rec
    assert rec["entries"] == len(entries) == 2, rec
    assert rec["ok"] is True, rec


def test_race_dual_drum_open_conflict_rejected(http):
    # 同一草稿皮已被越级工单占用时，第二张普通鼓也必须被拒，不能半绿
    http("POST", "/api/drums", _payload(mode="乙", drum_no="DRUM-RACE-B"))
    st, data = http(
        "POST",
        "/api/drums",
        {"drum_no": "DRUM-RACE-C", "hide_lot": "HIDE-01", "chrome_pct": 3.0, "status": "待开", "note": ""},
    )
    assert st in (400, 409), data
    assert "禁跨段开鼓" in (data.get("error") or ""), data


@pytest.mark.parametrize("slug", ["hides", "drums", "neuts"])
def test_race_pages_show_no_false_green(http, slug):
    http("POST", "/api/drums", _payload(mode="乙", drum_no="DRUM-RACE-B"))
    st, data = http("GET", f"/api/{slug}/summary")
    assert st == 200
    assert data.get("false_green") == [], data
