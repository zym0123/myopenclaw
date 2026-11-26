from types import ModuleType
from unittest.mock import Mock

import pytest
import yaml

from scripts import ensure_hermes_mcp, manage_assistant_git_mcp as adapter


@pytest.mark.parametrize("service", adapter.SERVICES.values())
def test_reapplying_service_removes_previous_tool_filter(service, monkeypatch):
    monkeypatch.setitem(adapter.sys.modules, "ensure_hermes_mcp", ensure_hermes_mcp)
    config = f"""mcp_servers:
  {service.server}:
    tools:
      include: [{service.probe_tool}]
    managed_by: agent-user-system
"""

    updated, _ = adapter.config_and_env(config, "", "enable", "x" * 32, service, private=True)

    server = yaml.safe_load(updated)["mcp_servers"][service.server]
    assert server["tools"] == {"resources": False, "prompts": False}
    assert server["headers"]["Authorization"] == f"Bearer ${{{service.key_name}}}"


def test_probe_accepts_additional_tools_but_requires_read_only_probe(monkeypatch):
    service = adapter.SERVICES["yuque"]
    discover = Mock(return_value=["mcp_yuque_list_repos", "mcp_yuque_get_doc"])
    call = Mock(return_value={"status": "complete"})
    handler = Mock(return_value=call)
    shutdown = Mock()
    for name, member, mock in (
        ("mcp_tool_discovery", "discover_mcp_tools", discover),
        ("mcp_tool_handlers", "_make_tool_handler", handler),
        ("mcp_tool_lifecycle", "shutdown_mcp_servers", shutdown),
    ):
        module = ModuleType(f"tools.{name}")
        setattr(module, member, mock)
        monkeypatch.setitem(adapter.sys.modules, module.__name__, module)
    monkeypatch.setattr(adapter, "OWNER", adapter.Path("unused"))
    monkeypatch.setattr(adapter.sys, "path", list(adapter.sys.path))
    monkeypatch.setenv("HERMES_HOME", "unused")
    monkeypatch.setattr("logging.disable", Mock())

    adapter.probe_tools(service)

    handler.assert_called_once_with(service.server, "list_repos", 15)
    call.assert_called_once_with({})
    discover.return_value = ["mcp_yuque_get_doc"]
    with pytest.raises(ValueError, match="unexpected_mcp_tools"):
        adapter.probe_tools(service)
    assert shutdown.call_count == 2
