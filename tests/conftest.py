# -*- coding: utf-8 -*-
"""lt11 越级开鼓夹具：环境、HTTP 适配、DB 查询。"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


@pytest.fixture
def env(tmp_path, monkeypatch):
    """每个用例独立库目录；动态连接路径保证隔离。"""
    monkeypatch.setenv("LEATHERTAN_DATA", str(tmp_path))
    monkeypatch.setenv("LAB_FRONTEND", str(FRONTEND))
    from db import ensure_db
    from auth import ensure_users, login
    from seed import seed_data

    ensure_users()
    ensure_db()
    seed_data()
    token = login("dispatcher", "leathertan")
    return SimpleNamespace(token=token, dir=tmp_path)


@pytest.fixture
def http(env):
    """直接打 http_core.handle，等价双请求脚本的同一入口。"""

    def call(method, path, body=None, token=None):
        from http_core import handle
        from session_util import COOKIE

        tok = env.token if token is None else token
        cookies = {COOKIE: tok} if tok else {}
        st, b, ct, *_rest = handle(method, path, body or {}, cookies, {})
        if isinstance(b, (bytes, bytearray)):
            try:
                data = json.loads(b.decode("utf-8"))
            except Exception:
                data = b.decode("utf-8", "replace")
        else:
            data = b
        return st, data

    return call


@pytest.fixture
def q(env):
    """只读查询。"""

    def run(sql, params=()):
        from db import connect

        with connect() as conn:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]

    return run
