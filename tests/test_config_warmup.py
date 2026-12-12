"""托管初始化时迁移启动方式，并在首次读取之前预热账号标签。"""

import json
from uuid import uuid4

import pytest
from app.core.background_tasks import BackgroundTaskRegistry
from auto_mas_core import Config, ConfigCollection
from pydantic import ValidationError

from auto_mas_maaend_adapter import config_service as config_service_module
from auto_mas_maaend_adapter import resource_loader
from auto_mas_maaend_adapter.config import MaaEndConfig
from auto_mas_maaend_adapter.config_service import MaaEndConfigService
from auto_mas_maaend_adapter.plugin import Plugin


@pytest.mark.parametrize(
    ("launch_mode", "controller", "expected"),
    [
        ("Client", "Win32-Front", "MaaEnd"),
        ("Client", "Win32-Other", "MAS"),
        ("Launcher", "Win32-Front", "Launcher"),
    ],
)
@pytest.mark.parametrize("restored", [False, True])
async def test_collection_signal_preloads_before_reading_options(
    monkeypatch, tmp_path_factory, launch_mode, controller, expected, restored
):
    install = tmp_path_factory.mktemp("maaend-warmup")
    (install / "interface.json").write_text("{}", encoding="utf-8")
    user_id = uuid4()
    script_id = uuid4()
    payload = {
        "Info": {"Name": "预热测试", "Path": str(install)},
        "Game": {"LaunchMode": launch_mode, "ControllerType": controller},
        "users": {
            "order": [{"uid": str(user_id), "type": "MaaEndUserConfig"}],
            "data": {
                str(user_id): {
                    "Info": {"SanityStrategy": "MAS"},
                    "Task": {
                        "IfProtocolSpace": True,
                        "SanityTaskType": "CrisisDrills",
                        "CrisisDrills": "CrisisDrillsTest",
                    },
                },
            },
        },
    }
    scripts = ConfigCollection.build(
        [MaaEndConfig],
        payload={
            "order": [{"uid": str(script_id), "type": "MaaEndConfig"}],
            "data": {str(script_id): payload},
        }
        if restored
        else None,
    )
    monkeypatch.setattr(Config, "ScriptConfig", scripts)
    service = MaaEndConfigService(
        scripts=scripts,
        read_resolution=lambda path: None,
        read_display_type=lambda exe, *, preferred_value_name: None,
    )
    resources = {
        "launchGameControllers": ["Win32-Front"],
        "crisisDrills": [{"value": "CrisisDrillsTest", "label": "测试关卡名称"}],
    }
    monkeypatch.setattr(
        config_service_module, "try_load_maaend_options", lambda path: resources
    )
    monkeypatch.setattr(
        resource_loader, "try_load_maaend_options", lambda path: resources
    )
    monkeypatch.setattr(
        config_service_module, "get_loaded_maaend_options", lambda path: resources
    )
    monkeypatch.setattr(
        config_service_module, "client_executable_path", lambda script: None
    )

    manager = BackgroundTaskRegistry()
    group = manager.register_group("test-maaend", max_running=1, max_retained=1)
    plugin = Plugin()
    plugin.bind_background_tasks(group)
    plugin._config_service = service
    await plugin.on_enable()
    try:
        await scripts.activate()
        if not restored:
            scripts.add(MaaEndConfig, uid=script_id, payload=payload)
            await scripts.commit()
        script = scripts[script_id]
        user = script.users[user_id]
        assert await group.drain(timeout=5)
        assert script.Game.LaunchMode == expected
        assert "详细任务：测试关卡名称" in {
            item["text"] for item in json.loads(user.Info.Tag)
        }
        assert await service.get_options(str(script.uid)) == resources
    finally:
        await plugin.on_disable()
        await manager.unregister_group(group)


async def test_legacy_launcher_loads_but_invalid_save_is_rejected(tmp_path_factory):
    from auto_mas_core.host.config import ConfigAggregateError

    exe = tmp_path_factory.mktemp("legacy-launcher") / "Other.exe"
    exe.touch()
    config = MaaEndConfig.build(payload={"Game": {"LauncherPath": str(exe)}})
    await config.activate()
    assert config.Game.LauncherPath == exe.resolve()
    with pytest.raises(ValidationError, match="终末地启动器路径无效"):
        await config.update(
            MaaEndConfig.model_validate({"Game": {"LauncherPath": str(exe)}})
        )
    with pytest.raises(ConfigAggregateError, match="终末地启动器路径无效"):
        config.Game.LauncherPath = exe
        await config.commit()
    assert config.Game.LauncherPath == exe.resolve()


@pytest.mark.parametrize("invalid_path", [123, None, ""])
async def test_bad_legacy_install_path_does_not_block_other_managed_configs(
    monkeypatch, tmp_path_factory, invalid_path
):
    missing, healthy = uuid4(), uuid4()
    install = tmp_path_factory.mktemp("valid-install")
    probes = []

    def load_options(root):
        probes.append(root)
        return {"launchGameControllers": ["Win32-Front"]}

    monkeypatch.setattr(resource_loader, "try_load_maaend_options", load_options)
    legacy_game = {"LaunchMode": "Client", "ControllerType": "Win32-Front"}
    scripts = ConfigCollection.build(
        [MaaEndConfig],
        payload={
            "order": [
                {"uid": str(uid), "type": "MaaEndConfig"} for uid in (missing, healthy)
            ],
            "data": {
                str(missing): {"Info": {"Path": invalid_path}, "Game": legacy_game},
                str(healthy): {"Info": {"Path": str(install)}, "Game": legacy_game},
            },
        },
    )
    await scripts.activate()

    assert scripts[missing].Info.Path is None
    assert scripts[missing].Game.LaunchMode == "Client"
    assert scripts[healthy].Game.LaunchMode == "MaaEnd"
    assert probes == [install.resolve()]


@pytest.mark.parametrize("path", [None, ""])
async def test_launcher_can_be_cleared_when_saving(tmp_path_factory, path):
    exe = tmp_path_factory.mktemp("launcher-to-clear") / "Launcher.exe"
    exe.touch()
    config = MaaEndConfig.build(payload={"Game": {"LauncherPath": str(exe)}})
    await config.activate()
    assert config.Game.LauncherPath == exe.resolve()
    await config.update(MaaEndConfig.model_validate({"Game": {"LauncherPath": path}}))
    assert config.Game.LauncherPath is None


def test_non_string_launcher_path_gives_a_validation_error():
    with pytest.raises(ValidationError):
        MaaEndConfig.model_validate({"Game": {"LauncherPath": 123}})
