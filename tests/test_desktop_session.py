"""分身详情读取和共享游戏安装目录的进程保护。"""

import json
from threading import get_ident
from unittest.mock import AsyncMock, Mock

import pytest
from app.api.scripts.management import ScriptGetIn, get_script
from app.config import ConfigCollection
from app.core import Config, Plugin
from app.execution_session.temporary import query_task_reason
from app.models.config import PluginRecord
from app.plugin.calls import CallGate
from app.utils import process as process_api

from auto_mas_maaend_adapter import plugin as maaend_plugin
from auto_mas_maaend_adapter.auto_proxy import _pc_client


@pytest.mark.parametrize(
    ("controller", "supported"), [("Desktop", True), ("Android", False)]
)
async def test_script_detail_reads_controller_off_event_loop(
    monkeypatch, tmp_path_factory, controller, supported
):
    install = tmp_path_factory.mktemp("maaend-desktop-support")
    (install / "zh_cn.json").write_text("{}", encoding="utf-8")
    (install / "interface.json").write_text(
        json.dumps(
            {
                "languages": {"zh_cn": "zh_cn.json"},
                "import": [],
                "controller": [
                    {"name": "Desktop", "type": "Win32"},
                    {"name": "Android", "type": "Adb"},
                ],
            }
        ),
        encoding="utf-8",
    )
    decl = maaend_plugin.Plugin().decl
    scripts = ConfigCollection.build([decl.script_type])
    await scripts.activate()
    script_id = scripts.add(
        decl.script_type,
        payload={
            "Info": {"Path": str(install)},
            "Game": {"ControllerType": controller},
        },
    )
    await scripts.commit()
    record = PluginRecord.build(
        info={"plugin_name": "maaend_adapter", "state": "enabled"}
    )
    await record.activate()
    record._plugin_cls = maaend_plugin.Plugin
    monkeypatch.setattr(Config, "ScriptConfig", scripts)
    monkeypatch.setattr(Plugin, "list_plugins", lambda: [record])
    monkeypatch.setattr(Plugin, "script_types", {record.uid: decl})
    monkeypatch.setattr(Plugin, "_calls", {record.uid: CallGate()})

    caller = get_ident()
    reads = []
    load = maaend_plugin.load_maaend_controller_protocol

    def observe_read(path, name):
        reads.append(get_ident())
        return load(path, name)

    monkeypatch.setattr(maaend_plugin, "load_maaend_controller_protocol", observe_read)
    detail = await get_script(ScriptGetIn(scriptId=str(script_id)))
    assert detail.code == 200, detail.message
    (item,) = detail.index
    assert item.desktopSessionSupported is supported
    assert item.desktopSessionReason == (None if supported else "unsupported_config")
    assert reads and caller not in reads
    assert await query_task_reason(scripts[script_id]) == item.desktopSessionReason


async def test_update_leaves_other_session_process_and_installation_alone(
    monkeypatch, tmp_path
):
    from auto_mas_core.host import utils_common_process_operations as proc

    game = tmp_path / "Endfield.exe"
    kill = AsyncMock()
    monkeypatch.setattr(process_api, "kill_process", kill)
    entry = (Mock(pid=100), {"name": "Endfield.exe", "exe": str(game)})
    monkeypatch.setattr(
        proc,
        "iter_scoped_process_info",
        lambda fields, current_session_only=False: (
            [] if current_session_only else [entry]
        ),
    )
    with pytest.raises(RuntimeError):
        _pc_client(game)
    monkeypatch.setattr(proc, "iter_scoped_process_info", lambda *a, **kw: [entry])
    with pytest.raises(RuntimeError):
        _pc_client(tmp_path / "other" / game.name)
    entry[1]["exe"] = None
    with pytest.raises(RuntimeError):
        _pc_client(game)
    kill.assert_not_awaited()
