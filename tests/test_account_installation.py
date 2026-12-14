from types import SimpleNamespace
from unittest.mock import AsyncMock

from auto_mas_core import TaskMode

from auto_mas_maaend_adapter import expander
from auto_mas_maaend_adapter.config import MaaEndConfig


async def test_updates_each_account_installation_once(tmp_path, monkeypatch):
    script = MaaEndConfig.build(
        payload={"Game": {"IfAutoUpdate": True, "LaunchMode": "MAS"}}
    )
    await script.activate()
    owner = SimpleNamespace(
        task_info=SimpleNamespace(mode=TaskMode.AUTO_PROXY),
        script_config=script,
        controller_protocol="Win32",
        _cloud_web=False,
        _updated_installations=set(),
    )
    update = AsyncMock(return_value=SimpleNamespace(status="UpToDate"))
    monkeypatch.setattr(expander, "ensure_game_updated", update)
    monkeypatch.setattr(expander, "point", lambda *args, **kwargs: None)
    monkeypatch.setattr(expander, "game_update_result", lambda *args: None)
    for name in ("B", "B", "C"):
        path = tmp_path / name / "game.exe"
        path.parent.mkdir(exist_ok=True)
        path.touch()
        info = SimpleNamespace(type="client", path=path)
        device = SimpleNamespace(
            control=SimpleNamespace(config=SimpleNamespace(info=info))
        )
        child = SimpleNamespace(device=device, user_config=None)
        assert await expander.MaaEndExpander._prepare_game_update(owner, child) is None
    assert [call.args[0].parent.name for call in update.await_args_list] == ["B", "C"]


async def test_independent_account_does_not_close_parent(monkeypatch):
    from unittest.mock import Mock

    script = MaaEndConfig.build()
    await script.activate()
    parent = object()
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
    close = AsyncMock()
    monkeypatch.setattr(expander, "close_emulator", close)
    await proxy.spawn(child)
    await proxy.finish()
    close.assert_not_awaited()
