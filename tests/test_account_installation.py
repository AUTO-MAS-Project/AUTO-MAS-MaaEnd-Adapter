from types import SimpleNamespace
from unittest.mock import AsyncMock

from auto_mas_core import TaskMode

from auto_mas_maaend_adapter import expander
from auto_mas_maaend_adapter.config import MaaEndConfig


async def test_independent_account_does_not_close_parent(monkeypatch):
    from unittest.mock import Mock

    script = MaaEndConfig.build()
    await script.activate()
    parent = SimpleNamespace(close=AsyncMock())
    task = SimpleNamespace(mode=TaskMode.AUTO_PROXY)
    node = SimpleNamespace(task_info=task, info=SimpleNamespace(params={}))
    proxy = expander.MaaEndExpander(node, script, device=parent)
    proxy.prepared = True
    monkeypatch.setattr(proxy, "_maintenance_window", AsyncMock(return_value=None))
    monkeypatch.setattr(proxy, "_restore_script_config_from_temp", AsyncMock())
    monkeypatch.setattr(proxy, "_cleanup_script_config_temp", Mock())
    monkeypatch.setattr(proxy, "_push_proxy_report", AsyncMock())
    child = SimpleNamespace(
        device=object(),
        game_start_attempted=True,
        keeps_game_on_finish=False,
        user_config=None,
        user_info=SimpleNamespace(uid=1, info=SimpleNamespace(user_id="default")),
    )
    monkeypatch.setattr(expander.UserExpander, "spawn", AsyncMock())
    close = parent.close
    await proxy.spawn(child)
    await proxy.finish()
    close.assert_not_awaited()
