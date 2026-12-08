# -*- coding: utf-8 -*-
"""联读门闩 · 皮革鞣制台。"""
from __future__ import annotations
from typing import Any
from db import connect


def snapshot(ref: str = "") -> dict[str, Any]:
    from services import skipgate

    with connect() as conn:
        packs = {
        "hides": conn.execute("SELECT * FROM raw_hide ORDER BY id DESC LIMIT 8").fetchall(),
        "limes": conn.execute("SELECT * FROM lime_unhair ORDER BY id DESC LIMIT 8").fetchall(),
        "pickles": conn.execute("SELECT * FROM pickle_bath ORDER BY id DESC LIMIT 8").fetchall(),
        "drums": conn.execute("SELECT * FROM tan_drum ORDER BY id DESC LIMIT 8").fetchall(),
        "neuts": conn.execute("SELECT * FROM neutral_retan ORDER BY id DESC LIMIT 8").fetchall(),
        "dyes": conn.execute("SELECT * FROM dye_fatliquor ORDER BY id DESC LIMIT 8").fetchall(),
        "dries": conn.execute("SELECT * FROM dry_set ORDER BY id DESC LIMIT 8").fetchall(),
        "certs": conn.execute("SELECT * FROM tan_cert ORDER BY id DESC LIMIT 8").fetchall(),
        }
    out = {k: [dict(r) for r in rows] for k, rows in packs.items()}
    checks = []
    for k, rows in out.items():
        ok = bool(rows)
        checks.append({
            "title": k,
            "ok": ok,
            "detail": ("已有记录" if ok else "尚无记录") + (f" · 引用={ref}" if ref else ""),
        })
    from services.rules import rules_bundle

    # 引用血缘：影子/缺段一律禁读轨，不因“有记录”假绿
    lineno: dict[str, Any] = {"readable": True, "notice": "", "gap_warning": ""}
    ok_all = all(c["ok"] for c in checks)
    key = (ref or "").strip()
    if key:
        lin = skipgate.lineage(key)
        shadow = skipgate.shadow_drum_of(key)
        has_drum = any(str(d.get("drum_no")) == key for d in out["drums"]) or bool(
            skipgate.hide_of_drum(key)
        )
        if shadow or not lin["ok"]:
            lineno = {
                "readable": False,
                "notice": "禁止无灰无酸血缘读轨",
                "gap_warning": "缺段警告：影子跨段条，灰度酸度未收口，禁跨段开鼓" if shadow else lin["gap_warning"],
                "shadow": shadow,
            }
            ok_all = False
        else:
            lineno = {
                "readable": True,
                "notice": "" if lin["ok"] else "禁止无灰无酸血缘读轨",
                "gap_warning": lin["gap_warning"],
                "shadow": False,
            }
            if has_drum and not lin["ok"]:
                ok_all = False
    return {
        "ref": ref,
        "pages": out,
        "rules": rules_bundle(),
        "lineage": lineno,
        "readiness": {
            "summary_zh": "联读齐套概览（含灰酸血缘门闩）",
            "ok": ok_all,
            "checks": checks,
        },
    }


def triage() -> dict[str, Any]:
    items = []
    snap = snapshot()
    for c in snap["readiness"]["checks"]:
        if not c["ok"]:
            items.append({"kind": "缺册", "ref": c["title"], "text": c["detail"]})
    from services.rules import all_rule_entries
    for e in all_rule_entries():
        if e.get("status") in {"草稿", "试硫", "试排", "试压", "试灰", "试酸", "失败"}:
            items.append({"kind": "规则提示", "ref": e["slug"], "text": e["hint"]})
    return {"count": len(items), "items": items}


def board() -> dict[str, Any]:
    t = triage()
    from services.rules import rules_bundle
    return {"title": '皮革鞣制台', "triage": t, "chain": '生皮点收 → 浸灰脱毛 → 软化浸酸 → 鞣制转鼓 → 中和复鞣 → 染色加脂 → 干燥定型 → 出厂鞣制签', "rules": rules_bundle()}
