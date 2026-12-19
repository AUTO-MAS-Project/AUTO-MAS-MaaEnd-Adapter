"""插件声明与执行器接线检查（不启动真实任务）。"""

from auto_mas_core import (
    AutoProxyWorker,
    ScriptConfigWorker,
    ScriptViewWorker,
    TaskMode,
)

from auto_mas_maaend_adapter.auto_proxy import AutoProxyTask
from auto_mas_maaend_adapter.config_session import ScriptConfigTask, ScriptViewTask
from auto_mas_maaend_adapter.expander import MaaEndExpander
from auto_mas_maaend_adapter.plugin import Plugin


def test_decl_covers_three_modes_and_configs():
    plugin = Plugin()
    assert plugin.script_type_key == "MaaEnd"
    assert plugin.decl.script_type.__name__ == "MaaEndConfig"
    assert plugin.decl.user_type.__name__ == "MaaEndUserConfig"
    assert plugin.decl.plan_type.__name__ == "MaaEndPlanConfig"
    assert plugin.decl.expander_class is MaaEndExpander
    assert set(plugin.decl.supported_modes) == {
        TaskMode.AUTO_PROXY,
        TaskMode.SCRIPT_CONFIG,
        TaskMode.SCRIPT_VIEW,
    }


def test_decl_declares_execution_session_capability():
    """执行会话检查仍由专项声明。"""
    decl = Plugin().decl
    assert decl.execution_session_check is not None


def test_script_config_keeps_execution_session_field():
    """执行会话字段由宿主 ExecutionSessionOwner 提供并持久化。"""
    from auto_mas_maaend_adapter.config import MaaEndConfig

    config = MaaEndConfig.model_validate({})
    assert config.execution_session.target == "main"

    legacy = MaaEndConfig.model_validate(
        {"execution_session": {"target": "child_session"}}
    )
    reloaded = MaaEndConfig.model_validate(
        legacy.model_dump(context={"audience": "persist"})
    )
    assert reloaded.execution_session.target == "child_session"


def test_decl_uses_standard_expander():
    from auto_mas_maaend_adapter.expander import MaaEndExpander

    assert Plugin().decl.expander_class is MaaEndExpander


def test_decl_declares_restore_pools():
    """账号页仍调宿主通用 /api/scripts/backup/*：池为空就取不到备份。"""
    from auto_mas_maaend_adapter.tools.restore_service import RESTORE_POOLS

    pools = Plugin().decl.restore_pools
    assert pools
    assert list(pools) == RESTORE_POOLS


def test_api_routes_use_plugin_namespace():
    paths = {route.path for route in Plugin().api_router.routes}
    assert "/api/plugin/maaend_adapter/maaend/options" in paths
    assert "/api/plugin/maaend_adapter/maaend/launcher-path" not in paths
    assert "/api/plugin/maaend_adapter/maaend/log-bundle" in paths
    assert not any("/backup/" in path for path in paths)


def test_maaend_options_keep_the_original_mcp_tool():
    from fastapi import FastAPI

    app = FastAPI()
    app.include_router(Plugin.api_router)
    tools = {
        op["operationId"]
        for path in app.openapi()["paths"].values()
        for op in path.values()
        if isinstance(op, dict) and op.get("x-auto-mas-mcp") is True
    }
    tool_id = "get_maaend_options_api_scripts_maaend_options_post"
    assert {name for name in tools if "maaend" in name} == {tool_id}
    operation = app.openapi()["paths"]["/api/plugin/maaend_adapter/maaend/options"][
        "post"
    ]
    assert operation["operationId"] == tool_id
    assert "controllerTypes" in operation["description"]


def test_workers_use_plugin_bases():
    assert issubclass(AutoProxyTask, AutoProxyWorker)
    assert AutoProxyTask.mode is TaskMode.AUTO_PROXY
    assert issubclass(ScriptConfigTask, ScriptConfigWorker)
    assert ScriptConfigTask.mode is TaskMode.SCRIPT_CONFIG
    assert issubclass(ScriptViewTask, ScriptViewWorker)
    assert ScriptViewTask.mode is TaskMode.SCRIPT_VIEW
