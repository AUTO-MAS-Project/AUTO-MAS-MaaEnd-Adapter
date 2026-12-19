"""托管、账号和计划编辑器的宿主契约。"""

import json
import os
import re
from email import message_from_bytes
from email.parser import BytesParser
from pathlib import Path
from shutil import copy2, copytree
from unittest.mock import Mock
from urllib.parse import urlsplit
from zipfile import ZipFile

import pytest
from app.api import plan_router, plugin_router
from app.api._config_editors import config_editor_context
from app.config import ConfigCollection, config_manager
from app.core import Config, Plugin
from app.core.background_tasks import BackgroundTaskRegistry
from app.core.i18n import I18nManager
from app.models.config import PluginRecord, PluginRegistryCollection
from app.plugin.calls import CallGate
from app.plugin.frontend import MountedFrontend
from app.plugin.http import HttpRegistry
from app.plugin.runtime.metadata import parse_to_plugin_record
from app.plugin.types import PluginState
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

import auto_mas_maaend_adapter

NAME = "maaend_adapter"
MODULE = "auto_mas_maaend_adapter"
SOURCE = Path(__file__).resolve().parents[1]
PACKAGE = Path(auto_mas_maaend_adapter.__file__).resolve().parent
PAGES = {"script", "user", "plan"}
LOCALES = ("zh-CN", "zh-TW", "en-US", "ja-JP", "de-DE", "sv-SE")


def frontend_mount():
    gate = CallGate()
    frontend = MountedFrontend.load(PACKAGE, NAME, "MaaEnd", "MaaEndPlanConfig", gate)
    assert frontend is not None
    assert frontend.diagnostics == []
    assert frontend.block_pages == frozenset()
    assert [
        (binding.surface, binding.scriptType, binding.planType, binding.page)
        for binding in frontend.bindings
    ] == [
        ("script", "MaaEnd", None, "script"),
        ("user", "MaaEnd", None, "user"),
        ("plan", None, "MaaEndPlanConfig", "plan"),
    ]
    return frontend


async def register_enabled_plugin(monkeypatch):
    registry = PluginRegistryCollection.build()
    await registry.activate()
    record_id = registry.add(
        PluginRecord,
        payload={"info": {"plugin_name": NAME, "state": PluginState.ENABLED}},
    )
    await registry.commit()
    monkeypatch.setattr(Config, "plugin_registry", registry)
    return registry[record_id]


@pytest.mark.asyncio
async def test_built_panels_served_for_native_mount(monkeypatch, tmp_path):
    frontend = frontend_mount()
    await register_enabled_plugin(monkeypatch)
    app = FastAPI()
    app.include_router(plugin_router)
    http = HttpRegistry()
    monkeypatch.setattr(Plugin, "http", http)
    http.bind_app(app)
    http.mount(NAME, [], frontend=frontend, gate=frontend.gate)
    root = f"/api/plugin/{NAME}/ui/{frontend.revision}"
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        for page in sorted(PAGES):
            page_info = frontend.pages[page]["web"]
            assert page_info.panelApi == 2
            assert page_info.entry == f"{page}.js"
            assert page_info.styles == [f"{page}.css"]

            js_resp = await client.get(f"{root}/{page}.js")
            assert js_resp.status_code == 200
            assert js_resp.headers["Content-Type"].startswith("text/javascript")
            assert js_resp.headers["X-Content-Type-Options"] == "nosniff"
            assert "__AUTO_MAS_PLUGIN_MODULE__" in js_resp.text
            assert "__AUTO_MAS_HOST__" in js_resp.text

            css_resp = await client.get(f"{root}/{page}.css")
            assert css_resp.status_code == 200
            assert css_resp.headers["Content-Type"].startswith("text/css")
            assert css_resp.headers["X-Content-Type-Options"] == "nosniff"

    catalogs = [
        json.loads((PACKAGE / "i18n" / f"{locale}.json").read_text(encoding="utf-8"))
        for locale in LOCALES
    ]
    assert all(catalog.keys() == catalogs[0].keys() for catalog in catalogs[1:])
    for filename in (
        "zh_CN.json",
        "zh_TW.json",
        "en.json",
        "ja.json",
        "de_DE.json",
        "sv_SE.json",
    ):
        (tmp_path / filename).write_text('{"core.test": "host"}', encoding="utf-8")
    manager = I18nManager(tmp_path)
    manager.set_package_roots({NAME: PACKAGE})
    for locale in LOCALES:
        messages, _ = await manager.get_messages(locale)
        panel = messages["plugins"][NAME]["panel"]
        assert (
            panel["ControllerType"] and panel["DailyOnceTasks"] and panel["planConfig"]
        )


@pytest.mark.asyncio
async def test_editor_blocks_and_scoped_routes(monkeypatch, isolated_host):
    from auto_mas_maaend_adapter.config import MaaEndConfig, MaaEndPlanConfig
    from auto_mas_maaend_adapter.plugin import Plugin as Adapter

    config = isolated_host
    scripts = ConfigCollection.build([MaaEndConfig])
    plans = ConfigCollection.build([MaaEndPlanConfig])
    await scripts.activate()
    await plans.activate()
    record = await register_enabled_plugin(monkeypatch)
    adapter = Adapter()
    adapter.bind_background_tasks(
        BackgroundTaskRegistry().register_group(NAME, max_running=1, max_retained=1)
    )
    record._plugin_cls = Adapter
    record._plugin = adapter
    monkeypatch.setattr(config, "ScriptConfig", scripts)
    monkeypatch.setattr(config, "PlanConfig", plans)
    monkeypatch.setitem(config_manager._collections, "ScriptConfig", scripts)
    monkeypatch.setitem(config_manager._collections, "PlanConfig", plans)
    monkeypatch.setattr(Plugin, "script_types", {record.uid: Adapter.decl})
    await adapter.pre_enable()
    frontend = frontend_mount()
    monkeypatch.setitem(Plugin._calls, record.uid, frontend.gate)
    app = FastAPI()
    app.include_router(plugin_router)
    app.include_router(plan_router)
    http = HttpRegistry()
    monkeypatch.setattr(Plugin, "http", http)
    http.bind_app(app)
    http.mount(
        NAME, [], router=Adapter.api_router, frontend=frontend, gate=frontend.gate
    )

    script_id, script = await config.add_script("MaaEnd")
    user_id, user = await config.add_user(str(script_id))
    plan_id, plan = await config.add_plan("MaaEndPlanConfig")
    script_mount = frontend.surface_mount(name=NAME, page="script")
    user_mount = frontend.surface_mount(name=NAME, page="user")
    plan_mount = frontend.surface_mount(name=NAME, page="plan")
    script_ui = config_editor_context(script)
    assert script_ui.blocks is None
    assert script_ui.frontendSurfaces == {"script": script_mount}
    user_ui = config_editor_context(user)
    assert user_ui.blocks is None
    assert user_ui.frontendSurfaces == {"user": user_mount}
    assert "ScriptConfig" in user.info.supported_modes
    assert all(
        hint["field"] != "edit_native"
        for hint in user._get_ui_hints().get("action", [])
    )
    assert [(pool.key, pool.kind) for pool in user_ui.backupTargets] == [
        ("mas", "user"),
        ("native", "script"),
    ]
    plan_ui = config_editor_context(plan)
    assert plan_ui.blocks is None
    assert plan_ui.frontendSurfaces == {"plan": plan_mount}
    assert any(
        hint["field"] == "Key" and hint["editable"]
        for hint in plan._get_ui_hints()["ALL"]
    )
    resource_before = user.info.server
    script.Game.ControllerType = "CloudWeb"
    await script.commit()
    assert not any(hint["field"] == "server" for hint in user._get_ui_hints()["info"])
    script.Game.ControllerType = "Win32-Front"
    await script.commit()
    assert any(hint["field"] == "server" for hint in user._get_ui_hints()["info"])
    assert user.info.server == resource_before

    prefix = f"/api/plugin/{NAME}"
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        headers = {
            "X-Plugin-Ui-Provider": NAME,
            "X-Plugin-Ui-Activation": frontend.activation_id,
            "X-Plugin-Ui-Page": "script",
        }
        response = await client.get(
            f"{prefix}/editor/script/{script_id}", headers=headers
        )
        assert response.json() == {"path": None, "executable": None, "launcher": None}
        assert (
            await client.get(
                f"{prefix}/editor/script/{script_id}/update", headers=headers
            )
        ).json() is None
        user_url = f"{prefix}/editor/user/{script_id}/{user_id}"
        assert (await client.get(user_url, headers=headers)).status_code == 403
        headers["X-Plugin-Ui-Page"] = "user"
        context = (await client.get(user_url, headers=headers)).json()
        assert context["quickConfig"] is True
        # 账号还未关联计划，草稿中选中它也应能立即预览当天任务。
        assert user.info.sanity_mode == "Fixed"
        assert user.info.auto_essence_mode == "Fixed"
        assert context["plans"][str(plan_id)]["key"] == plan.get_current_key()
        headers["X-Plugin-Ui-Page"] = "plan"
        plan_url = f"{prefix}/editor/plan/{plan_id}"
        plan_context = (await client.get(plan_url, headers=headers)).json()
        assert plan_context["mode"] == plan_context["currentSlot"] == "ALL"
        assert plan_context["inventoryDefaults"] == context["inventoryDefaults"]
        assert (await client.get(f"{plan_url}/options", headers=headers)).json()[
            "crisisDrills"
        ] == []
        response = await client.post(
            "/api/plan/update",
            headers=headers,
            json={
                "planId": str(plan_id),
                "data": {
                    "ALL": {
                        "Key": {
                            "SanityTaskType": "Essence",
                            "AutoEssenceMenu": "Random",
                        }
                    }
                },
            },
        )
        assert response.status_code == response.json()["code"] == 200, response.text
        assert plan.ALL.Key.SanityTaskType == "Essence"
        headers["X-Plugin-Ui-Activation"] = "stale"
        assert (await client.get(plan_url, headers=headers)).status_code == 409
        reply = await client.post(
            f"{prefix}/maaend/options", json={"scriptId": str(script_id)}
        )
        assert reply.status_code == 200 and reply.json()["code"] != 200
    api_paths = app.openapi()["paths"]
    assert f"{prefix}/maaend/options" in api_paths
    assert not any(path.startswith("/api/scripts/maaend") for path in api_paths)
    await adapter.on_disable()


async def test_plan_options_merge_routes_and_inventory(monkeypatch, tmp_path):
    from auto_mas_maaend_adapter import panel_api

    scripts = {}
    for name in ("a", "b"):
        scripts[name] = Mock(
            spec=panel_api.MaaEndConfig, Info=Mock(Path=tmp_path / name)
        )
    monkeypatch.setattr(panel_api.Config, "ScriptConfig", scripts)

    def options(path):
        items = [{"value": key, "label": key} for key in ("shared", path.name)]
        return {
            "crisisDrills": [],
            "essenceLocations": [],
            "essenceMenus": [],
            "essenceTargetWeaponGroups": [],
            "autoCollectGroups": [
                {
                    "value": "routes",
                    "label": "routes",
                    "region": "",
                    "regionLabel": "",
                    "configKey": "AutoCollectRoutes",
                    "options": items,
                    "defaultCases": ["shared", path.name],
                }
            ],
            "inventory": {
                "description": "targets",
                "inputs": items,
                "claimModes": items,
            },
        }

    monkeypatch.setattr(panel_api, "get_loaded_maaend_options", options)
    result = await panel_api.plan_options(panel_api.MaaEndPlanConfig())
    (group,) = result.autoCollectGroups
    assert group.defaultCases == ["shared", "a", "b"]
    for items in (group.options, result.inventory.inputs, result.inventory.claimModes):
        assert [item.value for item in items] == group.defaultCases


def _check_market_metadata(archive):
    [path] = [p for p in archive.namelist() if p.endswith(".dist-info/METADATA")]
    info = BytesParser().parsebytes(archive.read(path))
    for item in info.get_all("Project-URL", []):
        _, url = item.split(",", 1)
        parsed = urlsplit(url.strip())
        assert parsed.scheme in {"https", "http"} and parsed.netloc
    body = info.get_payload(decode=True).decode("utf-8")
    match = re.match(r"^\s*<!--\s*auto-mas:i18n\s+(.*?)\s*-->", body, re.DOTALL)
    assert match, "wheel 缺少插件市场多语言展示声明"
    display = json.loads(match[1])
    for locale in ("zh_CN", "en", "ja"):
        for field in ("display_name_i18n", "description_i18n"):
            value = display[field].get(locale)
            assert isinstance(value, str) and value.strip(), (field, locale)
        tags = display["tags_i18n"].get(locale)
        assert (
            isinstance(tags, list)
            and tags
            and all(isinstance(tag, str) and tag.strip() for tag in tags)
        ), locale


def test_wheel_contains_ui_and_locales(monkeypatch, tmp_path):
    if os.environ.get("GITHUB_ACTIONS") == "true":
        [wheel] = (SOURCE / "dist").glob("*.whl")
        assert not PACKAGE.is_relative_to(SOURCE / "src")
    else:
        from setuptools.build_meta import build_wheel

        checkout = tmp_path / "sources"
        checkout.mkdir()
        for filename in ("pyproject.toml", "README.md", "LICENSE"):
            copy2(SOURCE / filename, checkout)
        copytree(PACKAGE, checkout / "src" / MODULE)
        monkeypatch.chdir(checkout)
        wheel = tmp_path / build_wheel(str(tmp_path))
    with ZipFile(wheel) as archive:
        _check_market_metadata(archive)
        metadata = next(
            name for name in archive.namelist() if name.endswith(".dist-info/METADATA")
        )
        record = parse_to_plugin_record(
            message_from_bytes(archive.read(metadata)),
            import_name=MODULE,
            source="installed",
        )
        assert record is not None and record.info.plugin_name == NAME
        required = {
            f"{MODULE}/ui/manifest.json",
            *(f"{MODULE}/ui/{page}.js" for page in PAGES),
            *(f"{MODULE}/ui/{page}.css" for page in PAGES),
            *(f"{MODULE}/i18n/{locale}.json" for locale in LOCALES),
        }
        assets = {
            path.relative_to(PACKAGE.parent).as_posix()
            for folder in ("ui", "i18n")
            for path in (PACKAGE / folder).rglob("*")
            if path.is_file()
        }
        assert required <= assets <= set(archive.namelist())
        for asset in assets:
            assert archive.read(asset) == (PACKAGE.parent / asset).read_bytes()
