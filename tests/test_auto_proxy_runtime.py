"""从托管运行入口核对账号准入、MaaEnd 写盘队列和游戏收尾。"""

import asyncio
import base64
import json
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from app.config import ConfigCollection, config_manager
from app.core import History
from app.models.config.game import TRIGGER_TICKET, GameDeviceEntry, GameEntry
from app.models.emulator import DeviceInfo, DeviceStatus
from app.models.game_maintenance import MaintenanceWindow
from app.models.task import TaskItem, TaskMode, TaskScriptItem, TaskUserItem
from app.plugin.base.emulator import EmulatorControl
from app.plugin.base.game import DeviceHandle, GameControl
from app.services import script_install
from app.task.history_core import TaskHistorySession
from app.utils import MAAEND_TASKS, UTC4
from app.utils.common.io import (
    commit_native_config_snapshot,
    dir_fingerprint,
    mark_native_config_injected,
    read_native_config_snapshot,
    recover_native_config,
)
from pydantic import Field

from auto_mas_maaend_adapter import auto_proxy, expander
from auto_mas_maaend_adapter.config import MaaEndConfig, MaaEndUserConfig
from auto_mas_maaend_adapter.resource_loader import MaaEndResourceLoader
from auto_mas_maaend_adapter.tools.cloud_web_log import CloudWebLoginLog

TASK_NAMES = ("SeizeDeliveryJobs", "AutoEssence", "ProtocolSpace", "CloseGamePC")
_WAIT_MAAEND_STAGE = auto_proxy.AutoProxyTask._wait_maaend_stage


class BoundaryGame(GameEntry):
    class Info(GameEntry.Info):
        path: Path | None = None
        launch_path: Path | None = None

    info: Info = Field(default_factory=Info)


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def installation(tmp_path_factory):
    root = tmp_path_factory.mktemp("maaend-runtime")
    (root / "resource").mkdir()
    for executable in ("MaaEnd.exe", "Endfield.exe"):
        (root / executable).touch()
    _write_json(
        root / "interface.json",
        {
            "interface_version": 2,
            "name": "MaaEnd",
            "languages": {"zh_cn": "zh.json"},
            "controller": [
                {"name": "Win32-Front", "type": "Win32", "win32": {}},
                {"name": "Adb", "type": "Adb", "adb": {}},
                {"name": "CloudADB", "type": "Adb", "adb": {}},
            ],
            "resource": [{"name": "Default", "path": ["resource"]}],
            "import": ["ProtocolSpace.json"],
        },
    )
    _write_json(
        root / "zh.json",
        {"task.SceneManager.focus.color_match_failed_prefix": "颜色识别失败"},
    )
    options = {
        "ProtocolSpaceMode": {
            "type": "select",
            "cases": [{"name": "TargetInventory"}, {"name": "ByCount"}],
        },
        "SupplyPlanLimits": {
            "type": "input",
            "inputs": [{"name": "material", "label": "测试材料", "verify": "[0-9]+"}],
        },
        "ProtocolSpaceObtainModeClaim": {
            "type": "select",
            "cases": [{"name": "ObtainScaling2"}],
        },
        "ProtocolSpaceUseSpMedication": {
            "type": "select",
            "cases": [{"name": "UseMedication"}, {"name": "EndTask"}],
        },
    }
    _write_json(
        root / "ProtocolSpace.json",
        {
            "task": [
                {
                    "name": name,
                    "label": name,
                    "entry": name,
                    "option": list(options) if name == "ProtocolSpace" else [],
                }
                for name in (*TASK_NAMES, "AccountSwitch", "AndroidOpenGame")
            ],
            "option": options,
            "pretask": [{"name": "LaunchGamePC", "controller": ["Win32-Front"]}],
        },
    )
    return root


async def _build_task(
    root, accounts, *, controller="Win32-Front", close=False, takeover=False
):
    games = ConfigCollection.build([BoundaryGame])
    config_manager._collections["games"] = games
    await games.activate()
    game_uid = games.add(
        BoundaryGame,
        payload={
            "info": {
                "type": "client" if controller.startswith("Win32") else "emulator",
                "path": str(root / "Endfield.exe"),
            }
        },
    )
    await games.commit()
    game = games[game_uid]
    device_uid = game.devices.add(GameDeviceEntry)
    await game.devices.commit()
    config = MaaEndConfig.build(
        payload={
            "Info": {"Name": "测试托管", "Path": str(root)},
            "game": {"game_id": str(game_uid), "device_id": str(device_uid)},
            "Game": {
                "ControllerType": controller,
                "LaunchMode": "MaaEnd",
                "CloseOnFinish": close,
                "SetResolution": False,
            },
            "Run": {"RunTimesLimit": 2, "IfSaveLogBundle": False},
            "Update": {"TakeoverEnabled": takeover},
        }
    )
    await config.activate()
    task = TaskItem(info={"mode": TaskMode.AUTO_PROXY})
    await task.activate()
    script_id = task.scripts.add(
        TaskScriptItem,
        payload={"info": {"script_id": str(config.uid), "name": "测试托管"}},
    )
    await task.scripts.commit()
    script = task.scripts[script_id]
    for i, payload in enumerate(accounts):
        uid = config.users.add(
            MaaEndUserConfig, payload={**payload, "game": {"game_id": "@parent"}}
        )
        script.users.add(
            TaskUserItem,
            payload={"info": {"user_id": str(uid), "name": f"账号 {i + 1}"}},
        )
    await config.users.commit()
    await script.users.commit()
    control = Mock(spec=GameControl)
    control.config = game
    handle = (
        None
        if controller == "CloudWeb"
        else DeviceHandle(control=control, ticket=TRIGGER_TICKET, device_uid=device_uid)
    )
    runner = expander.MaaEndExpander(script, config, device=handle)
    runner._test_game = game
    runner.history = TaskHistorySession(task)
    return runner


def _write_queue(root, runner, enabled=TASK_NAMES, *, use_native=False):
    native_path = root / "config/mxu-MaaEnd.json"
    installed_config = {
        "instances": [{"id": "automas", "tasks": []}],
        "settings": {"language": "zh-CN"},
    }
    _write_json(native_path, installed_config)
    queue_path = (
        native_path
        if use_native
        else (
            Path("data")
            / runner.script_info.script_id
            / "Default/ConfigFile/mxu-MaaEnd.json"
        )
    )
    _write_json(
        queue_path,
        {
            **installed_config,
            "instances": [
                {
                    "id": "automas",
                    "name": "AUTO-MAS",
                    "tasks": [
                        {
                            "id": name,
                            "taskName": name,
                            "enabled": name in enabled,
                            "optionValues": {
                                "preserved": {"type": "switch", "value": True}
                            },
                        }
                        for name in TASK_NAMES
                    ],
                }
            ],
        },
    )
    return native_path


@pytest.fixture
def runtime(monkeypatch, installation):
    """MaaEnd 安装与写盘保持真实，只替换终末地及 MaaEnd 进程、网络和截图。"""
    launches = []
    attached_devices = []
    launch_controllers = []
    launch_configs = []
    launch_pretasks = []
    process_managers = []
    start_game, close_game = AsyncMock(), AsyncMock()
    monkeypatch.setattr(auto_proxy.AutoProxyTask, "_start_game", start_game)
    monkeypatch.setattr(
        auto_proxy.AutoProxyTask, "_capture_failure_shot", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        auto_proxy,
        "ClientProcess",
        lambda *, device=None: SimpleNamespace(kill=close_game),
    )
    monkeypatch.setattr(
        auto_proxy.process, "kill_process", AsyncMock(return_value=True)
    )
    monkeypatch.setattr(
        auto_proxy, "update_maaend_after_stage", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        expander.GameMaintenance, "get_active", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(expander.Notify, "send_notice", AsyncMock())
    monkeypatch.setattr(expander.Notify, "push_proxy_result", AsyncMock())
    monkeypatch.setattr(History, "record", AsyncMock())
    sleep = asyncio.sleep

    async def fast_sleep(delay, result=None):
        return await sleep(0 if delay in (1, 3) else delay, result)

    monkeypatch.setattr(auto_proxy.asyncio, "sleep", fast_sleep)

    async def launch(*args, **kwargs):
        settings = json.loads(
            (installation / "config/mxu-MaaEnd.json").read_text(encoding="utf-8")
        )
        launch_configs.append(settings)
        instance = settings["instances"][0]
        launches.append([task for task in instance["tasks"] if task["enabled"]])
        attached_devices.append(instance.get("savedDevice"))
        launch_controllers.append(instance.get("controllerName"))

    def make_process_manager():
        manager = SimpleNamespace(kill=AsyncMock(), launched_process=None)

        async def open_process(program, *args, **kwargs):
            if Path(program).stem == "go-service":
                launch_pretasks.append((Path(program), args, kwargs))
                manager.launched_process = SimpleNamespace(
                    returncode=0, communicate=AsyncMock(return_value=(b"", None))
                )
            else:
                await launch(program, *args, **kwargs)

        manager.open_process = open_process
        process_managers.append(manager)
        return manager

    monkeypatch.setattr(auto_proxy, "ProcessManager", make_process_manager)

    async def run_maaend_output(worker, offsets):
        lines = [
            line
            for task in launches[-1]
            for line in (
                f"任务开始: {task['taskName']}\n",
                f"任务完成: {task['taskName']}\n",
            )
        ]
        await worker.check_log(lines, datetime.now().astimezone(), if_stream_end=True)

    monkeypatch.setattr(
        auto_proxy.AutoProxyTask, "_wait_maaend_stage", run_maaend_output
    )
    return SimpleNamespace(
        launches=launches,
        attached_devices=attached_devices,
        launch_controllers=launch_controllers,
        launch_configs=launch_configs,
        launch_pretasks=launch_pretasks,
        process_managers=process_managers,
        start_game=start_game,
        close_game=close_game,
    )


@pytest.fixture
def cloud_web_installation(installation, monkeypatch):
    monkeypatch.setattr(expander, "IS_WINDOWS", True)
    interface_path = installation / "interface.json"
    interface = json.loads(interface_path.read_text())
    interface["controller"].append({"name": "CloudWeb", "type": "Win32", "win32": {}})
    _write_json(interface_path, interface)
    tasks_path = installation / "ProtocolSpace.json"
    tasks = json.loads(tasks_path.read_text())
    for task in tasks["task"]:
        task["controller"] = (
            ["CloudWeb"] if task["name"] == "AutoEssence" else ["Win32-Front"]
        )
    tasks["pretask"].append(
        {
            "name": "LaunchCloudWeb",
            "controller": ["CloudWeb"],
            "exec": "agent/go-service",
            "args": ["--pretask", "LaunchCloudWeb"],
        }
    )
    _write_json(tasks_path, tasks)
    launcher = installation / "agent/go-service"
    launcher.parent.mkdir()
    launcher.touch()
    shell = installation / "cloud-shell/maaend-cloud.exe"
    shell.parent.mkdir()
    shell.touch()
    return installation


@pytest.fixture
def cloud_window(monkeypatch):
    shell = {"hwnd": 2, "pid": 3, "created_at": 4.0}
    original_title = "MaaEnd CloudShell"
    find = Mock(return_value=shell)
    bind = Mock(
        side_effect=lambda root, *, window, title: {
            "window": window,
            "title": title,
            "original_title": original_title,
        }
    )
    close, restore = Mock(return_value=True), Mock(return_value=True)
    monkeypatch.setattr(auto_proxy, "find_cloud_shell", find)
    monkeypatch.setattr(auto_proxy, "bind_cloud_shell", bind)
    monkeypatch.setattr(auto_proxy, "close_cloud_shell", close)
    monkeypatch.setattr(auto_proxy, "restore_cloud_shell_title", restore)
    return SimpleNamespace(
        shell=shell, find=find, bind=bind, close=close, restore=restore
    )


@pytest.mark.parametrize("close", [False, True])
async def test_cloud_web_uses_a_bound_window_and_keeps_or_closes_its_shell(
    cloud_web_installation, runtime, cloud_window, monkeypatch, close
):
    root = cloud_web_installation
    runner = await _build_task(
        root, [{"Info": {"IfQuickConfig": False}}], controller="CloudWeb", close=close
    )
    runner.script_config.Game.IfAutoUpdate = True
    await runner.script_config.commit()
    native_path = _write_queue(
        root, runner, ("AutoEssence", "ProtocolSpace", "CloseGamePC")
    )
    queue_path = (
        Path("data")
        / runner.script_info.script_id
        / "Default/ConfigFile/mxu-MaaEnd.json"
    )
    stale_queue = json.loads(queue_path.read_text())
    source = stale_queue["instances"][0]
    source["controllerName"] = "Win32-Front"
    source["savedDevice"] = {"windowName": "Endfield"}
    stale_queue["instances"].append({"id": "other", "name": "AUTO-MAS", "tasks": []})
    if close:
        stale_queue["presetInitialized"] = False
    _write_json(queue_path, stale_queue)
    native_before = native_path.read_bytes()
    queue_before = queue_path.read_bytes()
    emulator = _bound_emulator(runner, monkeypatch)
    read_client = Mock(side_effect=AssertionError("CloudWeb 不读取本地客户端路径"))
    monkeypatch.setattr(auto_proxy, "client_executable_path", read_client)

    await asyncio.wait_for(runner.run(), timeout=5)

    runtime.start_game.assert_not_awaited()
    runtime.close_game.assert_not_awaited()
    emulator.open.assert_not_awaited()
    reader = MaaEndResourceLoader.get_loaded(root)
    assert reader.get_options()["cloudWebTasks"] == ["AutoEssence"]
    assert runner.script_info.user_list[0].status == "完成"
    assert runtime.launch_controllers == ["CloudWeb"]
    title = cloud_window.bind.call_args.kwargs["title"]
    assert title.startswith("MaaEnd CloudShell [AUTO-MAS ")
    assert runtime.attached_devices == [{"windowName": title}]
    assert runtime.launch_configs[0]["presetInitialized"] is True
    assert len(runtime.launch_configs[0]["instances"]) == 1
    assert runtime.launch_pretasks == []
    assert [[task["taskName"] for task in queue] for queue in runtime.launches] == [
        ["AutoEssence"]
    ]
    assert native_path.read_bytes() == native_before
    assert queue_path.read_bytes() == queue_before
    if close:
        cloud_window.close.assert_called_once_with(root, window=cloud_window.shell)
        cloud_window.restore.assert_not_called()
    else:
        cloud_window.close.assert_not_called()
        cloud_window.restore.assert_called_once_with(
            root,
            binding={
                "window": cloud_window.shell,
                "title": title,
                "original_title": "MaaEnd CloudShell",
            },
        )


@pytest.mark.parametrize(
    ("eligibility", "expected", "maintenance"),
    [
        ([(True, 1), (True, 1)], (), False),
        ([(True, 1)], ("账号 1",), False),
        ([(False, 3), (True, 0), (True, 1)], ("账号 3",), False),
        ([(True, 1), (True, 1)], (), True),
    ],
)
async def test_cloud_web_desktop_worker_admission_from_account_leases(
    cloud_web_installation,
    runtime,
    cloud_window,
    monkeypatch,
    eligibility,
    expected,
    maintenance,
):
    from app.execution_session import mirror
    from app.execution_session.remote_runner import (
        RemoteL3Runner,
        project_worker_script,
    )
    from app.execution_session.rpc_bridge import Accounts

    root = cloud_web_installation
    main = await _build_task(
        root,
        [
            {"Info": {"Status": enabled, "RemainedDay": days, "IfQuickConfig": False}}
            for enabled, days in eligibility
        ],
        controller="CloudWeb",
    )
    native_path = _write_queue(root, main, ("AutoEssence",))
    original = native_path.read_bytes()
    # One configured but not selected account must not participate.
    unselected = main.script_config.users.add(MaaEndUserConfig)
    await main.script_config.users.commit()

    settings = project_worker_script(main.script_config)
    child_config = MaaEndConfig.build(uid=main.script_config.uid, payload=settings)
    await child_config.activate()
    child_task, child_script = await mirror.restore(mirror.snapshot(main.script_info))
    assert not child_config.users
    child = expander.MaaEndExpander(child_script, child_config)
    child.history = TaskHistorySession(child_task)
    monkeypatch.setattr(expander.Notify, "user_statistic_targets", lambda _: ())
    monkeypatch.setattr(expander.Publisher, "send", AsyncMock())
    if maintenance:
        now = datetime.now().astimezone()
        expander.GameMaintenance.get_active.return_value = MaintenanceWindow(
            now - timedelta(minutes=1), now + timedelta(minutes=10)
        )

    host = RemoteL3Runner(main.script_info, main.script_config)
    first_user = child_script.user_list[0]
    busy = str(first_user.uid)
    first_attempt = True
    requested = []
    late_enable = not eligibility[0][0]

    async def call(method, **data):
        nonlocal first_attempt
        if method == "try_user":
            requested.append(data["uid"])
            if data["uid"] == busy and first_attempt:
                first_attempt = False
                return "busy"
        assert method not in {"try_group", "acquire_user_game"}
        result = await host.dispatch(method, data)
        assert len(host._held) <= 1
        if late_enable and method == "release_user" and data["uid"] == busy:
            # Simulate a user enabling a row again after its preflight lease.
            entry = main.script_config.users[first_user.info.user_id]
            entry.Info.Status = True
            await entry.commit()
        return result

    account = Accounts(
        SimpleNamespace(call=call, statistics=set()),
        MaaEndUserConfig,
        None,
        script_entry=child_config,
    )
    child.account_scope = account.open
    child.account_game_scope = account.game

    await asyncio.wait_for(child.run(), timeout=5)

    assert requested.count(busy) >= 2
    assert set(requested) == {str(user.uid) for user in child_script.user_list}
    assert not main.script_config.users[unselected].is_locked
    if late_enable:
        assert main.script_config.users[first_user.info.user_id].Info.Status
        assert requested.count(busy) == 2  # busy, then preflight; never dispatch it
    assert not host._held and not host.games.tickets and not child_config.users
    assert native_path.read_bytes() == original
    assert (
        tuple(user.name for user in child_script.user_list if user.status == "完成")
        == expected
    )
    assert len(runtime.launches) == cloud_window.bind.call_count == len(expected)
    if len(eligibility) == 2 and not maintenance:
        assert "只选择一个账号" in str(child.error)
        assert child_script._plugin_has_admitted_user is False
    elif maintenance:
        assert child.error is None and child_script.status == "跳过"
        assert all(user.status == "跳过" for user in child_script.user_list)
    else:
        assert child.error is None
        assert all(
            user.status == "跳过"
            for user, (enabled, days) in zip(
                child_script.user_list, eligibility, strict=True
            )
            if not enabled or not days
        )


async def test_cloud_web_rejects_another_shell_opened_after_binding(
    cloud_web_installation, runtime, cloud_window, monkeypatch
):
    root = cloud_web_installation
    runner = await _build_task(
        root, [{"Info": {"IfQuickConfig": False}}], controller="CloudWeb"
    )
    _write_queue(root, runner, ("AutoEssence",))
    operated_windows = []

    async def connect_after_window_replacement(worker, offsets):
        # A 的窗口已退出，MXU 搜索时只能看到另一安装的默认窗口。
        windows = {"MaaEnd CloudShell": 999}
        config = runtime.launch_configs[-1]
        # 首次运行的预设会接管活动实例，没有这轮保存的窗口标题。
        instance = config["instances"][0] if config.get("presetInitialized") else {}
        saved = instance.get("savedDevice", {})
        saved_title = saved.get("windowName")
        hwnd = windows.get(saved_title) if saved_title else next(iter(windows.values()))
        if hwnd is not None:
            operated_windows.append(hwnd)
        await worker.check_log(
            ["任务启动失败\n"], datetime.now().astimezone(), if_stream_end=True
        )
        worker.retryable = False

    monkeypatch.setattr(
        auto_proxy.AutoProxyTask, "_wait_maaend_stage", connect_after_window_replacement
    )
    await asyncio.wait_for(runner.run(), timeout=5)

    assert len(runtime.launches) == 1
    assert operated_windows == []
    assert runner.script_info.user_list[0].status == "异常"
    cloud_window.close.assert_not_called()


async def test_cloud_web_refuses_to_run_with_an_old_mxu_instance(
    cloud_web_installation, runtime, cloud_window
):
    root = cloud_web_installation
    runner = await _build_task(
        root, [{"Info": {"IfQuickConfig": False}}], controller="CloudWeb"
    )
    _write_queue(root, runner, ("AutoEssence",))
    auto_proxy.process.kill_process.return_value = False

    await asyncio.wait_for(runner.run(), timeout=5)

    assert runtime.launches == []
    cloud_window.bind.assert_not_called()
    cloud_window.close.assert_not_called()
    assert runner.script_info.user_list[0].status == "异常"


@pytest.mark.parametrize("stopped", [False, True])
@pytest.mark.parametrize("close", [False, True])
async def test_cloud_web_honors_close_setting_on_failure_or_stop(
    cloud_web_installation, runtime, cloud_window, monkeypatch, stopped, close
):
    root = cloud_web_installation
    runner = await _build_task(
        root, [{"Info": {"IfQuickConfig": False}}], controller="CloudWeb", close=close
    )
    _write_queue(root, runner, ("AutoEssence",))
    entered = asyncio.Event()

    async def fail_or_wait(worker, offsets):
        if stopped:
            entered.set()
            await asyncio.Future()
        await worker.check_log(
            ["任务启动失败\n"], datetime.now().astimezone(), if_stream_end=True
        )
        worker.retryable = False

    monkeypatch.setattr(auto_proxy.AutoProxyTask, "_wait_maaend_stage", fail_or_wait)
    job = asyncio.create_task(runner.run())
    try:
        if stopped:
            await asyncio.wait_for(entered.wait(), timeout=5)
            job.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(job, timeout=5)
        else:
            await asyncio.wait_for(job, timeout=5)
    finally:
        if not job.done():
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)

    assert len(runtime.launches) == 1
    assert runtime.process_managers[0].kill.await_count >= 2
    assert cloud_window.close.call_count == int(close)
    assert cloud_window.restore.call_count == int(not close)


async def test_cloud_web_reports_missing_shell(cloud_web_installation, runtime):
    root = cloud_web_installation
    runner = await _build_task(
        root, [{"Info": {"IfQuickConfig": False}}], controller="CloudWeb"
    )
    _write_queue(root, runner, ("AutoEssence",))
    (root / "cloud-shell/maaend-cloud.exe").unlink()
    await asyncio.wait_for(runner.run(), timeout=5)
    assert "缺少云终末地网页启动组件" in str(runner.error)
    assert runtime.launches == []


async def test_cloud_web_tracks_a_new_shell_and_keeps_it_for_login(
    cloud_web_installation, runtime, cloud_window, monkeypatch
):
    root = cloud_web_installation
    runner = await _build_task(
        root, [{"Info": {"IfQuickConfig": False}}], controller="CloudWeb", close=True
    )
    _write_queue(root, runner, ("AutoEssence",))
    cloud_window.find.side_effect = [None, cloud_window.shell]

    async def login_prompt(worker, offsets):
        # 模拟壳刚起来，MaaFramework 已记下登录识别，而 MXU 的弹窗还在等待用户。
        worker.maaend_process_manager.launched_process = SimpleNamespace(
            pid=10, returncode=None, stdout=asyncio.StreamReader()
        )
        worker.maaend_log_path.parent.mkdir(exist_ok=True)
        worker.maaend_log_path.with_name("maafw.log").write_bytes(_WEB_LOGIN_HIT)
        await _WAIT_MAAEND_STAGE(worker, offsets)
        assert worker._cloud_shell_binding["window"] == cloud_window.shell

    monkeypatch.setattr(auto_proxy.AutoProxyTask, "_wait_maaend_stage", login_prompt)
    await asyncio.wait_for(runner.run(), timeout=5)
    user = runner.script_info.user_list[0]
    assert len(runtime.launches) == 1
    assert user.status == "异常"
    assert "需要重新登录" in user.result
    assert cloud_window.find.call_count == 2
    [(program, args, kwargs)] = runtime.launch_pretasks
    assert program == root / "agent/go-service"
    assert args == ("--pretask", "LaunchCloudWeb")
    assert kwargs["cwd"] == root
    assert not kwargs["owned"]
    cloud_window.close.assert_not_called()
    cloud_window.restore.assert_called_once()


_WEB_LOGIN_HIT = (
    b'[INF] reco [result={"box":[490,240,100,25],'
    b'"name":"__ScenePrivateCloudWebLoginRequired"}]\n'
)


@pytest.mark.parametrize("name", ["maafw.log", "maa.log"])
def test_cloud_web_login_log_uses_new_complete_success_records(tmp_path, name):
    log_path = tmp_path / name
    log_path.write_bytes(_WEB_LOGIN_HIT)
    reader = CloudWebLoginLog(tmp_path)
    with log_path.open("ab") as log:
        log.write(_WEB_LOGIN_HIT.replace(b"[490,240,100,25]", b"null"))
        log.write(_WEB_LOGIN_HIT[:-1])
        log.flush()
        assert not reader.login_required()
        log.write(b"\n")
    assert reader.login_required()
    assert not reader.login_required()
    log_path.unlink()
    log_path.write_bytes(_WEB_LOGIN_HIT)
    assert reader.login_required()


@pytest.mark.parametrize(
    ("scenario", "routine"),
    [
        ("both", ["ProtocolSpace", "AutoEssence"]),
        ("stock_completed", ["AutoEssence"]),
        ("essence_off", ["ProtocolSpace"]),
        ("native", ["ProtocolSpace", "AutoEssence"]),
        ("essence_retry", ["ProtocolSpace", "AutoEssence"]),
        ("delivery_failure", []),
    ],
)
async def test_stage_queue_keeps_each_task_independent(
    installation, runtime, monkeypatch, scenario, routine
):
    """送货失败阻断日常，已完成的日常节点即使同阶段重试也不再入队。"""
    runner = await _build_task(
        installation,
        [
            {
                "Info": {
                    "SanityStrategy": "Native" if scenario == "native" else "Inventory",
                    "AutoEssenceMode": "Native" if scenario == "native" else "Fixed",
                },
                "Task": {
                    **{f"If{name}": False for name in MAAEND_TASKS},
                    "IfSanity": True,
                    "IfSeizeDeliveryJobs": True,
                    "IfProtocolSpace": True,
                    "IfAutoEssence": scenario != "essence_off",
                    "IfAutoCollect": False,
                    "AutoEssenceSpecifiedLocation": "test_location",
                    "SupplyPlanLimits": '{"material":"10"}',
                    "DailyOnceTasks": '["ProtocolSpace", "AutoEssence"]',
                },
                "Data": {
                    "PeriodTaskRecords": json.dumps(
                        {
                            "daily": {
                                "ProtocolSpace": datetime.now(tz=UTC4).strftime(
                                    "%Y-%m-%d"
                                )
                            }
                        }
                    )
                }
                if scenario == "stock_completed"
                else {},
            }
        ],
    )
    native_path = _write_queue(installation, runner)
    original_native = native_path.read_bytes()

    async def upstream_result(worker, offsets):
        lines = []
        for task in runtime.launches[-1]:
            name = task["taskName"]
            failure = (
                scenario == "delivery_failure" and name == "SeizeDeliveryJobs"
            ) or (
                scenario == "essence_retry"
                and len(runtime.launches) == 2
                and name == "AutoEssence"
            )
            result = "失败" if failure else "完成"
            lines.extend([f"任务开始: {name}\n", f"任务{result}: {name}\n"])
        await worker.check_log(lines, datetime.now().astimezone(), if_stream_end=True)

    monkeypatch.setattr(auto_proxy.AutoProxyTask, "_wait_maaend_stage", upstream_result)
    await asyncio.wait_for(runner.run(), timeout=5)

    expected = [["SeizeDeliveryJobs"]]
    if scenario == "delivery_failure":
        expected.append(["SeizeDeliveryJobs"])
    else:
        expected.append(routine)
    if scenario == "essence_retry":
        expected.append(["AutoEssence"])
    assert [[t["taskName"] for t in queue] for queue in runtime.launches] == expected
    assert runner.script_info.user_list[0].status == (
        "异常" if scenario == "delivery_failure" else "完成"
    )
    if scenario == "native":
        assert [task["optionValues"] for task in runtime.launches[1]] == [
            {"preserved": {"type": "switch", "value": True}},
            {"preserved": {"type": "switch", "value": True}},
        ]
    elif "ProtocolSpace" in routine:
        assert (
            runtime.launches[1][0]["optionValues"]["ProtocolSpaceMode"]["caseName"]
            == "TargetInventory"
        )
    assert native_path.read_bytes() == original_native


def _bound_emulator(runner, monkeypatch):
    from auto_mas_core.host import core

    device = DeviceInfo("测试设备", DeviceStatus.ONLINE, "127.0.0.1:5555")
    emulator = SimpleNamespace(open=AsyncMock(return_value=device), close=AsyncMock())
    if runner._cloud_web:
        return emulator
    control = Mock(spec=EmulatorControl)
    control.config = runner._test_game
    control.open = emulator.open
    control.close = emulator.close
    control.device_info = AsyncMock(return_value=device)
    control.resolve_device = Mock(return_value=SimpleNamespace(emulator_type="general"))
    runner.device = DeviceHandle(
        control=control,
        ticket=TRIGGER_TICKET,
        device_uid=next(iter(runner._test_game.devices.keys())),
    )
    monkeypatch.setattr(
        core,
        "MaaFWManager",
        SimpleNamespace(
            convert_adb=AsyncMock(return_value=SimpleNamespace(name=device.title))
        ),
    )
    return emulator


@pytest.mark.parametrize("controller", ["Win32-Front", "Adb"])
async def test_empty_queue_leaves_game_and_emulator_untouched(
    controller, installation, runtime, monkeypatch
):
    runner = await _build_task(
        installation, [{"Info": {"IfQuickConfig": False}}], controller=controller
    )
    _write_queue(installation, runner, ())
    emulator = _bound_emulator(runner, monkeypatch) if controller == "Adb" else None

    await asyncio.wait_for(runner.run(), timeout=5)

    runtime.start_game.assert_not_awaited()
    runtime.close_game.assert_not_awaited()
    if emulator is not None:
        emulator.open.assert_not_awaited()
        emulator.close.assert_not_awaited()
    assert runtime.launches == []
    user = runner.script_info.user_list[0]
    assert user.status == "异常"
    assert len(user.logs) == 1
    assert "没有可执行任务" in user.result


@pytest.mark.parametrize(
    ("controller", "package", "tasks"),
    [
        ("Adb", "com.hypergryph.endfield", ["ProtocolSpace"]),
        ("CloudADB", "", ["AndroidOpenGame", "ProtocolSpace"]),
    ],
)
async def test_emulator_uses_bound_device_and_keeps_it_running(
    controller, package, tasks, installation, runtime, monkeypatch
):
    runner = await _build_task(
        installation, [{"Info": {"IfQuickConfig": False}}], controller=controller
    )
    _write_queue(installation, runner, ("ProtocolSpace",))
    emulator = _bound_emulator(runner, monkeypatch)

    await asyncio.wait_for(runner.run(), timeout=5)

    emulator.open.assert_awaited_once_with(
        runner.device.device_uid, package or None, ticket=runner.device.ticket
    )
    assert runtime.attached_devices == [{"adbDeviceName": "测试设备"}]
    assert [[task["taskName"] for task in queue] for queue in runtime.launches] == [
        tasks
    ]
    assert runner.script_info.user_list[0].status == "完成"
    emulator.close.assert_not_awaited()


async def test_trailing_disabled_and_expired_accounts_do_not_run_or_close_game(
    installation, runtime
):
    runner = await _build_task(
        installation,
        [
            {"Info": {"IfQuickConfig": False, "RemainedDay": 1}},
            {"Info": {"IfQuickConfig": False, "Status": False}},
            {"Info": {"IfQuickConfig": False, "RemainedDay": 0}},
        ],
    )
    _write_queue(installation, runner, ("ProtocolSpace",))

    await asyncio.wait_for(runner.run(), timeout=5)

    assert [user.status for user in runner.script_info.user_list] == [
        "完成",
        "跳过",
        "跳过",
    ]
    configs = list(runner.script_config.users.values())
    assert [account.Info.RemainedDay for account in configs] == [0, -1, 0]
    assert runtime.start_game.await_count == 1
    runtime.close_game.assert_not_awaited()


@pytest.mark.parametrize("stopped", [False, True])
async def test_update_progress_queue_finishes_and_keeps_terminal_result(
    installation, runtime, monkeypatch, stopped
):
    runner = await _build_task(installation, [{"Info": {"IfQuickConfig": False}}])
    _write_queue(installation, runner, ("ProtocolSpace",))
    progress_queued = asyncio.Event()

    async def publish_status(root_path, log_offsets, *, on_status, **kwargs):
        on_status("下载完成")
        on_status("开始应用更新")
        progress_queued.set()
        if stopped:
            await asyncio.Future()
        return None

    monkeypatch.setattr(auto_proxy, "update_maaend_after_stage", publish_status)
    if stopped:
        runner.start()
        try:
            await asyncio.wait_for(progress_queued.wait(), timeout=5)
        finally:
            await asyncio.wait_for(runner.stop(), timeout=5)
    else:
        await asyncio.wait_for(runner.run(), timeout=5)

    user = runner.script_info.user_list[0]
    (update_log,) = (
        record for record in user.logs.values() if record.phase == "Update"
    )
    assert update_log.content == ["下载完成\n", "开始应用更新\n"]
    assert update_log.status == ("MaaEnd 更新被中止" if stopped else "跳过更新")
    assert user.status == ("已取消" if stopped else "完成")


@pytest.mark.parametrize("failure", ["swapped_install", "invalid_interface"])
async def test_recovery_restores_install_and_previous_native_queue_before_check(
    installation, runtime, failure
):
    runner = await _build_task(
        installation, [{"Info": {"IfQuickConfig": False, "Base": "native"}}]
    )
    native_path = _write_queue(
        installation, runner, ("ProtocolSpace",), use_native=True
    )
    original_config = native_path.read_bytes()
    script_id = runner.script_info.script_id
    snapshot = Path("data") / script_id / "Temp"
    assert commit_native_config_snapshot(
        snapshot, native_path.parent, script_id=script_id
    )
    _write_json(native_path, {"injected": True})
    mark_native_config_injected(snapshot, native_path.parent, script_id=script_id)

    interface = installation / "interface.json"
    original_interface = interface.read_bytes()
    workspace = script_install.workspace(installation)
    if failure == "swapped_install":
        journal = workspace / "transaction.json"
        _write_json(
            journal,
            {
                "root": str(installation.resolve()),
                "files": {},
                "original_files": script_install.tree_hashes(installation, Event()),
            },
        )
        installation.rename(workspace / "previous")
    else:
        journal = workspace / "runtime-interface.json"
        _write_json(
            journal,
            {
                "original": base64.b64encode(original_interface).decode(),
                "injected": base64.b64encode(b"{}").decode(),
            },
        )
        interface.write_bytes(b"{}")

    await asyncio.wait_for(runner.run(), timeout=5)

    assert (installation / "MaaEnd.exe").is_file()
    assert interface.read_bytes() == original_interface
    assert native_path.read_bytes() == original_config
    assert not journal.exists()
    assert [[task["taskName"] for task in queue] for queue in runtime.launches] == [
        ["ProtocolSpace"]
    ]
    assert runner.script_info.user_list[0].status == "完成"


async def test_all_users_in_maintenance_leave_installation_untouched(
    installation, runtime, monkeypatch
):
    runner = await _build_task(
        installation,
        [{"Info": {"RemainedDay": 1}}, {"Info": {"RemainedDay": 0}}],
        takeover=True,
    )
    # 待恢复的记录无法解析。进入安装恢复会报错，只有在维护检查提前返回时才能保留。
    journal = script_install.workspace(installation) / "runtime-interface.json"
    _write_json(journal, {"interrupted": True})
    before = journal.read_bytes()
    notice = AsyncMock()
    monkeypatch.setattr(expander, "push_maintenance_notice", notice)
    now = datetime.now().astimezone()
    window = MaintenanceWindow(now - timedelta(hours=1), now + timedelta(hours=1))
    monkeypatch.setattr(
        expander.GameMaintenance, "get_active", AsyncMock(return_value=window)
    )

    await asyncio.wait_for(runner.run(), timeout=5)

    assert runner.script_info.status == "跳过"
    maintained, expired = runner.script_info.user_list
    assert (maintained.status, expired.status) == ("跳过", "跳过")
    assert "游戏维护中" in maintained.result
    assert "剩余天数不足" in expired.result
    assert journal.read_bytes() == before
    runtime.start_game.assert_not_awaited()
    runtime.close_game.assert_not_awaited()
    notice.assert_awaited_once()


async def _independent_device(root):
    games = config_manager.get_collection("games")
    folder = root / "B"
    folder.mkdir()
    exe, launcher = folder / "Endfield.exe", folder / "Launcher.exe"
    exe.touch()
    launcher.touch()
    uid = games.add(
        BoundaryGame,
        payload={
            "info": {"type": "client", "path": str(exe), "launch_path": str(launcher)}
        },
    )
    await games.commit()
    game = games[uid]
    device_uid = game.devices.add(GameDeviceEntry)
    await game.devices.commit()
    control = Mock(spec=GameControl)
    control.config = game
    control.is_running = AsyncMock(return_value=True)
    independent = DeviceHandle(
        control=control, ticket=TRIGGER_TICKET, device_uid=device_uid
    )
    return independent


async def test_validate_account_before_update_and_dispatch(installation, monkeypatch):
    root = installation
    runner = await _build_task(root, [{}])
    _write_queue(root, runner)
    script = runner.script_config
    script.Game.LaunchMode = "MAS"
    script.Game.IfAutoUpdate = True
    await script.commit()
    parent = runner.device
    parent.control.config.info.launch_path = root / "missing" / "Launcher.exe"
    await parent.control.config.commit()

    independent = await _independent_device(root)
    control = independent.control
    uid = control.config.uid
    device_uid = independent.device_uid
    exe = control.config.info.path
    account = next(script.users.values())
    user = runner.script_info.user_list[0]
    monkeypatch.setattr(runner, "_maintenance_window", AsyncMock(return_value=None))
    monkeypatch.setattr(runner, "_restore_script_config_from_temp", AsyncMock())
    update = AsyncMock(return_value=SimpleNamespace(status="UpToDate"))
    monkeypatch.setattr(expander, "ensure_game_updated", update)
    monkeypatch.setattr(expander, "point", Mock())
    monkeypatch.setattr(expander, "game_update_result", Mock())
    dispatch, failed = AsyncMock(), AsyncMock()
    monkeypatch.setattr(expander.UserExpander, "spawn", dispatch)
    monkeypatch.setattr(runner, "record_user_state", failed)
    try:
        assert await runner.check() is None
        await runner.spawn(runner.build_worker(user, account, device=parent))
        assert "启动器路径无效" in failed.await_args.kwargs["reason"]
        account.game.game_id = uid
        await account.commit()
        assert account.game.device_id == "-"
        await runner.spawn(runner.build_worker(user, account, device=None))
        assert "未选择游戏设备" in failed.await_args.kwargs["reason"]
        update.assert_not_awaited()
        dispatch.assert_not_awaited()
        control.is_running.assert_not_awaited()
        account.game.device_id = device_uid
        await account.commit()
        valid = runner.build_worker(user, account, device=independent)
        await runner.spawn(valid)
        assert update.await_args.args[0] == exe
        dispatch.assert_awaited_once_with(valid)
    finally:
        runner._install_access.close()


async def test_native_launch_passes_account_launcher_to_process(
    installation, monkeypatch
):
    root = installation
    path = root / "ProtocolSpace.json"
    data = json.loads(path.read_text(encoding="utf8"))
    data["pretask"][0].update(
        {
            "exec": "agent/go-service",
            "args": ["--pretask", "LaunchGamePC"],
            "option": ["LaunchGamePCRegion", "LaunchGamePCLauncherPath"],
        }
    )
    data["option"].update(
        {
            "LaunchGamePCRegion": {
                "type": "select",
                "cases": [{"name": "CN"}],
                "default_case": "CN",
            },
            "LaunchGamePCLauncherPath": {
                "type": "select",
                "cases": [
                    {"name": "Auto"},
                    {"name": "Manual", "option": ["LaunchGamePCLauncherExe"]},
                ],
                "default_case": "Auto",
            },
            "LaunchGamePCLauncherExe": {
                "type": "input",
                "inputs": [
                    {"name": "LauncherExe", "default": "", "pipeline_type": "string"}
                ],
            },
        }
    )
    _write_json(path, data)
    (root / "agent").mkdir(exist_ok=True)
    (root / "agent/go-service").touch()
    runner = await _build_task(root, [{}])
    assert runner.device.control.config.info.launch_path is None
    independent = await _independent_device(root)
    launcher = independent.control.config.info.launch_path
    account = next(runner.script_config.users.values())
    account.game.game_id = independent.control.config.uid
    account.game.device_id = independent.device_uid
    await account.commit()
    worker = runner.build_worker(
        runner.script_info.user_list[0], account, device=independent
    )
    worker.maaend_root_path = root
    worker.launcher_game_setting_options = {
        "LaunchGamePCLauncherPath": {"type": "select", "value": "Auto"}
    }
    verify = Mock()
    run = AsyncMock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr(auto_proxy, "verify_launcher_signature", verify)
    monkeypatch.setattr(auto_proxy.ProcessRunner, "run_process", run)
    monkeypatch.setattr(auto_proxy, "push_dispatch_log", AsyncMock())
    await worker._apply_launcher_game_settings(preserve_running_game=True)
    verify.assert_called_once_with(launcher)
    args = run.await_args.args
    assert args[1:3] == ("--pretask", "LaunchGamePC")
    options = json.loads(args[-1])
    assert options["LaunchGamePCLauncherPath"] == "Manual"
    assert options["LaunchGamePCLauncherExe"]["LauncherExe"] == str(launcher)
    assert (
        worker.launcher_game_setting_options["LaunchGamePCLauncherPath"]["value"]
        == "Auto"
    )


@pytest.mark.parametrize("broken", [False, True])
async def test_failed_game_update_only_blocks_shared_directory(
    installation, monkeypatch, broken
):
    runner = await _build_task(installation, [{}, {}, {}])
    script = runner.script_config
    script.Game.IfAutoUpdate = True
    await script.commit()
    runner.controller_protocol = "Win32"
    independent = await _independent_device(installation)
    accounts = list(script.users.values())
    accounts[-1].game.game_id = independent.control.config.uid
    accounts[-1].game.device_id = independent.device_uid
    await accounts[-1].commit()
    failure = (
        OSError("写入失败")
        if broken
        else SimpleNamespace(status="NeedManualUpdate", message="请手动更新")
    )
    update = AsyncMock(side_effect=[failure, SimpleNamespace(status="UpToDate")])
    monkeypatch.setattr(expander, "ensure_game_updated", update)
    monkeypatch.setattr(expander, "point", Mock())
    monkeypatch.setattr(expander, "game_update_result", Mock())
    monkeypatch.setattr(expander, "push_dispatch_log", AsyncMock())
    monkeypatch.setattr(runner, "_maintenance_window", AsyncMock(return_value=None))
    monkeypatch.setattr(runner, "_restore_script_config_from_temp", AsyncMock())
    dispatch, failed = AsyncMock(), AsyncMock()
    monkeypatch.setattr(expander.UserExpander, "spawn", dispatch)
    monkeypatch.setattr(runner, "record_user_state", failed)
    users = runner.script_info.user_list
    for user, account, device in zip(
        users, accounts, [runner.device, runner.device, independent], strict=True
    ):
        worker = runner.build_worker(user, account, device=device)
        await runner.spawn(worker)
    assert [call.args[0] for call in update.await_args_list] == [
        installation / "Endfield.exe",
        independent.control.config.info.path,
    ]
    assert [call.args[0] for call in failed.await_args_list] == users[:2]
    for call in failed.await_args_list:
        assert call.kwargs["status"] == "异常"
        assert ("写入失败" if broken else "请手动更新") in call.kwargs["reason"]
    dispatch.assert_awaited_once_with(worker)


async def test_pending_injected_is_recorded_before_swap_for_crash_recovery(
    installation, monkeypatch
):
    """换入前须先写入 pending_injected，确保 swap_in_dir 返回后、记 injected 前崩溃也能恢复。"""

    runner = await _build_task(
        installation, [{"Info": {"IfQuickConfig": False, "Base": "shared"}}]
    )
    native_path = _write_queue(
        installation, runner, ("ProtocolSpace",), use_native=True
    )
    _write_queue(installation, runner, ("AutoEssence",), use_native=False)
    original_config = native_path.read_bytes()

    script_id = runner.script_info.script_id
    snapshot = Path("data") / script_id / "Temp"
    assert commit_native_config_snapshot(
        snapshot, native_path.parent, script_id=script_id
    )

    user = runner.script_info.user_list[0]
    account = next(iter(runner.script_config.users.values()))
    worker = runner.build_worker(user, account, device=runner.device)
    worker.cur_user_item = user
    worker.cur_user_config = account
    worker.cur_user_uid = user.user_id
    worker.maaend_process_manager = SimpleNamespace(kill=AsyncMock())
    worker.maaend_exe_path = installation / "MaaEnd.exe"
    worker.maaend_set_path = native_path.parent
    monkeypatch.setattr(
        auto_proxy.process, "kill_process", AsyncMock(return_value=True)
    )

    def crash_before_mark(*_args, **_kwargs):
        raise RuntimeError("simulated crash after swap_in_dir returned")

    monkeypatch.setattr(auto_proxy._utils_io, "mark_native_config_injected", crash_before_mark)
    with pytest.raises(RuntimeError, match="simulated crash after swap_in_dir returned"):
        await worker.set_maaend(None)

    state = read_native_config_snapshot(snapshot, expected_script_id=script_id)
    assert state is not None
    assert state.injected is None
    assert state.pending_injected == dir_fingerprint(native_path.parent)
    assert native_path.read_bytes() != original_config

    assert (
        recover_native_config(snapshot, native_path.parent, expected_script_id=script_id)
        == "restored"
    )
    assert native_path.read_bytes() == original_config


async def test_native_base_does_not_record_baseline_as_pending_injected(
    installation, monkeypatch
):
    """原生模式来源与基线指纹一致时，不得记为 pending_injected，中断恢复不应重换原目录。"""

    runner = await _build_task(
        installation, [{"Info": {"IfQuickConfig": False, "Base": "native"}}]
    )
    native_path = _write_queue(
        installation, runner, ("ProtocolSpace",), use_native=True
    )
    original_config = native_path.read_bytes()

    script_id = runner.script_info.script_id
    snapshot = Path("data") / script_id / "Temp"
    assert commit_native_config_snapshot(
        snapshot, native_path.parent, script_id=script_id
    )

    user = runner.script_info.user_list[0]
    account = next(iter(runner.script_config.users.values()))
    worker = runner.build_worker(user, account, device=runner.device)
    worker.cur_user_item = user
    worker.cur_user_config = account
    worker.cur_user_uid = user.user_id
    worker.maaend_process_manager = SimpleNamespace(kill=AsyncMock())
    worker.maaend_exe_path = installation / "MaaEnd.exe"
    worker.maaend_set_path = native_path.parent
    monkeypatch.setattr(
        auto_proxy.process, "kill_process", AsyncMock(return_value=True)
    )

    def crash_before_swap(*_args, **_kwargs):
        raise RuntimeError("simulated crash before swap_in_dir")

    monkeypatch.setattr(auto_proxy._utils_io, "swap_in_dir", crash_before_swap)
    with pytest.raises(RuntimeError, match="simulated crash before swap_in_dir"):
        await worker.set_maaend(None)

    state = read_native_config_snapshot(snapshot, expected_script_id=script_id)
    assert state is not None
    assert state.injected is None
    assert state.pending_injected is None

    # 恢复时原配置未变，不得触发 swap_in_dir 重换整目录。
    def fail_reswap(*_args, **_kwargs):
        raise AssertionError("should not re-swap native dir")

    monkeypatch.setattr("app.utils.common.io.swap_in_dir", fail_reswap)
    assert (
        recover_native_config(snapshot, native_path.parent, expected_script_id=script_id)
        == "intact"
    )
    assert native_path.read_bytes() == original_config
