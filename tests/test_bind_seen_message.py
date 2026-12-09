"""创建助手时把"验证码消息"预置进 Feishu 去重表。

背景（2026-12-09 实测）：验证码在助手启动前由独立监听器收取；监听器关闭后
飞书会重投该事件，刚上线的网关把它当普通消息，助手于是"回答"了验证码。
Hermes 的飞书适配器会跳过 ``feishu_seen_message_ids.json`` 里的消息 id
（TTL 24h），所以只要在网关启动前把该 id 写进去，重投就会被丢弃。
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "bind_agent.py"
PROOF_ID = "om_x100b7eb8e1d9e8a0c32def0f979432d"


def _load():
    spec = importlib.util.spec_from_file_location("bind_agent_seen", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def bind_agent():
    return _load()


def _materialize(bind_agent, tmp_path, **kwargs):
    return bind_agent.materialize_profile(
        tmp_path,
        bind_agent.Credential("cli_test", "secret", "ou_test", "feishu"),
        model_env={"DEEPSEEK_API_KEY": "sk-test", "GLM_API_KEY": ""},
        profile_id="aabbccdd",
        create_home=True,
        owner_id="owner1",
        **kwargs,
    )


def _seen(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))["message_ids"]


def test_proof_message_is_seeded_before_the_gateway_starts(bind_agent, tmp_path):
    record = _materialize(bind_agent, tmp_path, challenge_message_id=PROOF_ID)
    seen_file = Path(record["profile_dir"]) / "feishu_seen_message_ids.json"
    assert seen_file.is_file(), "去重表必须随 profile 一起产生"
    entries = _seen(seen_file)
    assert PROOF_ID in entries
    assert isinstance(entries[PROOF_ID], (int, float))
    # 其它 profile 文件不受影响
    profile = Path(record["profile_dir"])
    for name in ("config.yaml", ".env", "SOUL.md", "gateway_state.json"):
        assert (profile / name).is_file(), name


def test_no_seed_without_a_proof_message(bind_agent, tmp_path):
    record = _materialize(bind_agent, tmp_path)
    seen_file = Path(record["profile_dir"]) / "feishu_seen_message_ids.json"
    assert not seen_file.exists(), "没有验证码消息时不应凭空写文件"


@pytest.mark.parametrize("bad", ["", "short", "has space", "x" * 200, None, 123])
def test_invalid_message_id_is_ignored(bind_agent, tmp_path, bad):
    record = _materialize(bind_agent, tmp_path, challenge_message_id=bad)
    seen_file = Path(record["profile_dir"]) / "feishu_seen_message_ids.json"
    assert not seen_file.exists()


def test_existing_entries_are_preserved(bind_agent, tmp_path):
    """幂等：已有去重表时只追加，不清空历史。"""
    target = tmp_path / "profiles" / "aabbccdd"
    target.mkdir(parents=True)
    (target / "feishu_seen_message_ids.json").write_text(
        json.dumps({"message_ids": {"om_existing0000001": 1796786949.6}}),
        encoding="utf-8",
    )
    bind_agent._seed_seen_message_id(target, PROOF_ID)
    entries = _seen(target / "feishu_seen_message_ids.json")
    assert entries["om_existing0000001"] == 1796786949.6
    assert PROOF_ID in entries


def test_corrupt_file_is_replaced_not_fatal(bind_agent, tmp_path):
    target = tmp_path
    (target / "feishu_seen_message_ids.json").write_text("{not json", encoding="utf-8")
    bind_agent._seed_seen_message_id(target, PROOF_ID)
    assert PROOF_ID in _seen(target / "feishu_seen_message_ids.json")


def test_node_scripts_forward_the_proof_message_id():
    """监听器返回 message_id，创建脚本把它传进 binder 的 payload。"""
    scanner = (REPO_ROOT / "scripts" / "feishu_scan_owner.mjs").read_text(encoding="utf-8")
    assert "message_id: messageId" in scanner
    register = (REPO_ROOT / "scripts" / "feishu_register_app.mjs").read_text(encoding="utf-8")
    assert "challengeMessageId: verified.message_id" in register
    assert "challenge_message_id: request.challengeMessageId" in register