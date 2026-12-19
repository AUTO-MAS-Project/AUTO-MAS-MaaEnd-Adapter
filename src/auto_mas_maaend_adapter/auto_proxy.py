#   AUTO-MAS: A Multi-Script, Multi-Config Management and Automation Software
#   Copyright © 2025-2026 AUTO-MAS Team
#   This file is part of AUTO-MAS.
#   AUTO-MAS is free software: you can redistribute it and/or modify
#   it under the terms of the GNU Affero General Public License as
#   published by the Free Software Foundation, either version 3 of
#   the License, or (at your option) any later version.
#   AUTO-MAS is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty
#   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See
#   the GNU Affero General Public License for more details.
#   You should have received a copy of the GNU Affero General Public License
#   along with AUTO-MAS. If not, see <https://www.gnu.org/licenses/>.
#   Contact: DLmaster_361@163.com
# TODO(插件化)：MaaFramework 的接口模型、任务选项与预任务计划由 MaaFW 适配器拆出的
# auto-mas-maafw-interface 库提供。
# 转发宿主模块，宿主或 MaaFW 服务提供接口后删除。
import asyncio
import io
import json
import re
import tempfile
import uuid
from collections import deque
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from time import monotonic, time, time_ns
from typing import Any

from auto_mas_core import AutoProxyWorker
from auto_mas_core.adapters.script import (
    begin_attempt,
    point,
)
from auto_mas_core.host.core import Config, Notify, Publisher
from auto_mas_core.host.core_history import aggregate_data
from auto_mas_core.host.models_emulator import DeviceInfo
from auto_mas_core.host.models_notification import LocalNotice
from auto_mas_core.host.models_schema import (
    HistoryAggregationItem,
    HistoryAttachmentInput,
    HistoryWrite,
    WSTaskNoticeData,
)
from auto_mas_core.host.models_task import LogRecord
from auto_mas_core.host.services import (
    capture_adb,
    capture_win32,
    execute_script_task,
)
from auto_mas_core.host.task_failure_capture_core import FailureCapture
from auto_mas_core.host.task_proxy_helpers import (
    CONFIG_BASE_NATIVE,
    push_dispatch_log,
)
from auto_mas_core.host.utils import (
    MAAEND_AUTO_COLLECT_TASK,
    MAAEND_DELIVERY_TASK,
    MAAEND_RUN_MOOD_BOOK,
    MAAEND_TASKS,
    UTC4,
    LogMonitor,
    ProcessInfo,
    ProcessManager,
    ProcessRunner,
    get_logger,
    log_box,
    process,
)
from auto_mas_core.host.utils import io as _utils_io
from auto_mas_core.host.utils import log as _log
from auto_mas_core.host.utils import process as _host_process

# MaaFramework 的 interface 解析、任务选项与预任务计划由 MaaFW 适配器发布的库提供，
# 不在本模块复制其逻辑，也不再从宿主 app.task.MaaFW 导入。
from maafw_interface.embedded_labels import Labels as _Labels
from maafw_interface.embedded_labels import mxu_option_values as _mxu_option_values
from maafw_interface.host.device_config import find_controller, match_controller_windows
from maafw_interface.host.host_client import device_adb
from maafw_interface.interface import load_interface_model
from maafw_interface.interface.task_config import (
    build_task_option_maps,
    normalize_task_options_by_task,
)
from maafw_interface.runner.run_plan import (
    build_pretask_plans,
    select_resource,
)

from . import notifications as _format_maaend
from .config import MaaEndUserConfig
from .config_session import maaend_config_base, maaend_mas_config_dir
from .history import FailureReplay, save_history
from .inventory_report import (
    INVENTORY_REPORT_RULE,
    InventoryReport,
    TaskRewardReport,
    inventory_resolve,
    load_reward_groups,
    merge_gain_entries,
)
from .push_log import MAAEND_PUSH_RULES, maaend_plain_text, maaend_resolve
from .resource_loader import (
    CLOUD_WEB_CONTROLLER,
    CLOUD_WEB_LAUNCH_PRETASK,
    MaaEndResourceLoader,
    get_loaded_maaend_options,
    load_maaend_interface_i18n,
    load_maaend_task_i18n,
    maaend_task_option_supported,
    maaend_task_supported,
)
from .tools import replace_account_switch_task
from .tools.backup_archive import archive_mas_runtime_backup, read_overlay_values
from .tools.cloud_shell import (
    CloudShellBinding,
    CloudShellWindow,
    bind_cloud_shell,
    close_cloud_shell,
    find_cloud_shell,
    restore_cloud_shell_title,
)
from .tools.cloud_web_log import CloudWebLoginLog
from .tools.log_bundle import export_failure_logs
from .tools.log_statistics import parse_maaend_failed_tasks, parse_maaend_statistics
from .update_takeover import (
    read_new_mxu_logs,
    snapshot_mxu_logs,
    update_maaend_after_stage,
)

log_source = _log.sources
has_process_window = _host_process.manager.has_process_window
wait_process_window_ready = _host_process.manager.wait_process_window_ready

logger = get_logger("MaaEnd 自动代理")

_MAAEND_ACCOUNT_SWITCH_TASK = "AccountSwitch"
_MAAEND_ANDROID_OPEN_GAME_TASK = "AndroidOpenGame"
_MAAEND_GAME_SETTING_PRETASK = "__MXU_PRETASK__GameSetting"
_LAUNCH_GAME_PC = "LaunchGamePC"
_MAAEND_LAUNCH_GAME_PRETASK = f"__MXU_PRETASK__{_LAUNCH_GAME_PC}"
_MAAEND_CLOSE_GAME_TASK = "CloseGamePC"
_CLOUD_WEB_LAUNCH_TASK = f"__MXU_PRETASK__{CLOUD_WEB_LAUNCH_PRETASK}"
_CLOUD_WEB_LOGIN_MESSAGE = "云终末地网页端需要重新登录，请在壳窗口完成登录后重试"
_CLOUD_WEB_UNMANAGED_TASKS = {
    _MAAEND_ACCOUNT_SWITCH_TASK,
    _MAAEND_CLOSE_GAME_TASK,
    "CloseGameCloudWeb",
}
_AUTOMAS_GAME_PRE_ACTION_ID = "automas-endfield"
# 终末地 PC 客户端进程名固定，MAS 接管启动前据此避免重复拉起
_MAAEND_CLIENT_PROCESS = "Endfield.exe"
_MAAEND_SANITY_TASK_NAMES = {"ProtocolSpace", "AutoEssence"}
_MXU_TASKS_COMPLETED = re.compile(
    r"收到 state-changed，已刷新运行时状态,\s*kind:\s*tasks-completed\s*$"
)


def _pc_client(expected: Path | None):
    """MXU 不能按 PID 连接，绑定和原生启动均须排除同名目标。"""
    from auto_mas_core.host.utils_common_process_operations import (
        iter_scoped_process_info,
    )

    clients = [
        (proc.pid, info["exe"])
        for proc, info in iter_scoped_process_info(["name", "exe"])
        if (info["name"] or "").casefold() == "endfield.exe"
    ]
    if not clients:
        return None
    current = {
        proc.pid
        for proc, _ in iter_scoped_process_info(["name"], current_session_only=True)
    }
    pid, path = clients[0]
    if (
        len(clients) != 1
        or pid not in current
        or not path
        or expected
        and Path(path).resolve() != expected.resolve()
    ):
        raise RuntimeError("无法唯一确定当前会话中的终末地客户端")
    return ProcessInfo(pid=pid, exe=path)


def _confirm_pc_window(root: Path, target: ProcessInfo) -> None:
    """MXU 只能按 PI 规则选窗口，启动前核验它看到的唯一目标。"""
    import win32gui
    import win32process

    from .config.binding import PC

    controller = find_controller(load_interface_model(root), PC)
    matches = match_controller_windows(controller)
    if len(matches) != 1:
        raise RuntimeError(
            f"当前 MaaEnd 控制器匹配到 {len(matches)} 个窗口，无法唯一确定游戏窗口"
        )
    hwnd = matches[0].hWnd
    if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
        raise RuntimeError("终末地窗口不可见或已最小化")
    left, top, right, bottom = win32gui.GetClientRect(hwnd)
    if right <= left or bottom <= top:
        raise RuntimeError("终末地窗口客户区为空")
    if (
        win32process.GetWindowThreadProcessId(hwnd)[1] != target.pid
        or _pc_client(Path(target.exe)) != target
    ):
        raise RuntimeError("当前 MaaEnd 控制器匹配的窗口不属于预期游戏进程")


def _describe_maaend_pretask_failure(
    task_name: str, *, output: str, returncode: int
) -> str:
    """将上游启动诊断转换为可操作提示，完整输出另行保留在日志中。"""

    if task_name == _MAAEND_LAUNCH_GAME_PRETASK:
        hints = (
            (
                "无法找到启动器",
                "MaaEnd 未能找到官方启动器，请检查启动器安装记录及 MaaEnd 原生启动配置。",
            ),
            (
                "填写的 launcher.exe 路径无效",
                "MaaEnd 启动器路径无效，请在 MaaEnd 原生配置中重新选择 Launcher.exe。",
            ),
            (
                "failed to find launcher install directory",
                "MaaEnd 未能找到官方启动器安装目录。请检查 MaaEnd 的区服选择和启动器安装记录，"
                "新版 MaaEnd 可在 MAS 中手动指定启动器路径，旧版请更新 MaaEnd。",
            ),
            (
                "failed to start launcher",
                "MaaEnd 未能打开官方启动器。请确认启动器能手动打开、文件存在且运行权限一致。",
            ),
            (
                "launcher window not found",
                "MaaEnd 未找到启动器窗口。请检查区服选择，以及启动器是否停留在更新、登录或确认弹窗。",
            ),
            (
                "failed to initialize maa framework",
                "MaaEnd 自动化组件初始化失败。请检查 MaaEnd 安装文件是否完整，或重新安装 MaaEnd。",
            ),
            (
                "game window not found after launching",
                "MaaEnd 等待游戏窗口超时。请检查游戏启动报错及启动器更新状态，或切换其他启动方式。",
            ),
            (
                "failed to run launcher pipeline",
                "MaaEnd 未能完成启动器操作。请检查启动器是否存在更新、登录或确认弹窗，"
                "或切换为「启动器启动」/「MAS 启动」。",
            ),
        )
        for marker, hint in hints:
            if marker in output.casefold():
                return hint
        action = "启动游戏"
    else:
        action = "应用游戏显示设置"
    return (
        f"MaaEnd {action}失败（退出码 {returncode}），尚未识别具体原因。"
        "请导出问题包排查，原始错误已保留在日志中。"
    )


def _load_json_dict(value: object) -> dict[str, object]:
    """读取配置中的 JSON 对象，兼容运行时直接传入字典。"""

    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            data = json.loads(value)
        except json.JSONDecodeError:
            return {}
        if isinstance(data, dict):
            return data
    return {}


def _load_json_list(value: object) -> list[str]:
    """读取配置中的 JSON 字符串列表。"""

    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        try:
            data = json.loads(value)
        except json.JSONDecodeError:
            return []
        if isinstance(data, list):
            return [str(item) for item in data if str(item).strip()]
    return []


def _task_enabled_for_mode(task_name: object, enabled: object, mode: str) -> bool:
    """按送货/日常/自动采集阶段筛选 MaaEnd 任务。"""

    name = str(task_name)
    if mode == "Delivery":
        return bool(enabled) and name in {
            MAAEND_DELIVERY_TASK,
            _MAAEND_ACCOUNT_SWITCH_TASK,
        }
    if mode == "AutoCollect":
        return bool(enabled) and name in {
            MAAEND_AUTO_COLLECT_TASK,
            _MAAEND_ACCOUNT_SWITCH_TASK,
        }
    if mode == "Routine":
        return bool(enabled) and name not in {
            MAAEND_DELIVERY_TASK,
            MAAEND_AUTO_COLLECT_TASK,
        }
    raise ValueError(f"未知 MaaEnd 运行模式: {mode}")


def _select_auto_collect_routes(
    mode: str,
    selections: dict[str, list[str] | None],
    groups: list[dict[str, Any]],
    now: datetime,
) -> dict[str, list[str]]:
    """按东四区三日周期选择路线，沿用路线编号顺序以保持已有排程。"""
    cycle_index = now.date().toordinal() % 3
    selected_by_key = {}
    for key in ("AutoCollectRoutes", "AutoCollectCommonRoutes"):
        category_groups = [group for group in groups if group["configKey"] == key]
        available = {
            option["value"] for group in category_groups for option in group["options"]
        }
        # 自然排序使 Route16 排在 Route15 后，新增地区分组不会重排原路线。
        ordered = sorted(
            available,
            key=lambda name: (
                name.rstrip("0123456789"),
                int(name[len(name.rstrip("0123456789")) :] or 0),
            ),
        )
        selected = selections[key]
        if selected is None:
            selected = [
                value for group in category_groups for value in group["defaultCases"]
            ]
        elif set(selected) - available:
            logger.warning(
                "MaaEnd 自动采集的部分已选项不再受当前版本支持，已忽略；"
                "请在自动采集配置中重新确认选择，旧路线不会自动转换为新物品"
            )
        selected_by_key[key] = {
            route
            for index, route in enumerate(ordered)
            if route in selected
            and (
                mode == "Concentrated"
                and cycle_index == 0
                or mode == "Distributed"
                and index % 3 == cycle_index
            )
        }
    return {
        group["value"]: [
            option["value"]
            for option in group["options"]
            if option["value"] in selected_by_key[group["configKey"]]
        ]
        for group in groups
    }


def _disable_removed_tasks(
    maaend_tasks: list[dict[str, object]],
    task_i18n: dict[str, str],
) -> set[str]:
    """禁用当前 MaaEnd 版本已移除的任务条目，返回被移除的任务名。

    MaaEnd 更新可能删除或合并旧任务，其加载配置时会静默移除无效条目；
    若注入的运行配置里只剩这类条目，MaaEnd 会以“没有启用的任务”拒绝启动，
    自动代理也会因该任务永不回报完成而反复重试。
    """

    removed_names: set[str] = set()
    for task in maaend_tasks:
        task_name = str(task.get("taskName"))
        if task_name.startswith("__MXU_") or task_name in task_i18n:
            continue
        task["enabled"] = False
        removed_names.add(task_name)
    return removed_names


def _place_managed_task(
    tasks: list[dict[str, object]],
    *,
    task_name: str,
    task_id: str,
    controller_type: str,
    enabled: bool,
    first: bool,
) -> dict[str, object]:
    """补齐 MAS 托管的上游任务，并固定在任务列表首尾。"""

    matching = [task for task in tasks if task.get("taskName") == task_name]
    task = (
        matching[0]
        if matching
        else {
            "id": task_id,
            "taskName": task_name,
            "expanded": False,
            "optionValues": {},
        }
    )
    task["enabled"] = enabled
    enabled_by_controller = task.setdefault("enabledByController", {})
    if isinstance(enabled_by_controller, dict):
        enabled_by_controller[controller_type] = True

    tasks[:] = [item for item in tasks if item.get("taskName") != task_name]
    if first:
        tasks.insert(0, task)
    else:
        tasks.append(task)
    return task


class _EffectiveTask(MaaEndUserConfig.TaskFields, frozen=True):
    sanity_strategy: str


class AutoProxyTask(AutoProxyWorker):
    """执行一个 MaaEnd 账号的自动代理，在该账号的设备与配置锁内收尾。

    本类是 L4 自动代理执行器：生命周期由基类 AutoProxyWorker 驱动
    （check() → prepare() → main_logic() → finish()），设备与配置分别借用
    L3 展开器持有的 DeviceHandle 与已锁账号配置。运行总时限由所属层
    （调度器/基类）负责，本类不自建超时包装。
    """

    def __init__(self, expander, user, config, *, device=None):
        """绑定展开器、账号运行节点、已锁配置与设备借用面，初始化本轮运行状态。"""
        super().__init__(expander, user, config, device=device)

        self.script_config = expander.script_config
        self._replay = FailureReplay()
        # 设备沿用基类的 emulator 属性（借 L3 持有的设备票），这里不覆盖。
        self.emulator_info: DeviceInfo | None = None
        # 失败截图走宿主已有的 MaaFramework 轻量截图能力，不再由 manager 注入。
        self.capture_adb = capture_adb
        self.capture_win32 = capture_win32
        # 本轮产生的诊断截图（含启动器、分身回传）；收尾报告按此清单取图。
        self.error_screenshot_paths: list[Path] = []
        self._failure_shots: dict[uuid.UUID, Path] = {}
        # 账号任务前/后脚本的成对标记：前置跑过才收尾后置，且每账号只收尾一次。
        self._user_scripts_started = False
        # 日志停滞判断的自持进度表（新基类不再提供 is_log_stalled）。
        self._log_progress: dict[str, tuple[object, float]] = {}
        # 节点详情推送素材：旧基类 user_state 已移除，改由本执行器自持。
        self.push_log: list[tuple[str, str, float]] = []
        self.push_log_mode = "汇总"
        # 后台写入句柄：替代旧基类的 callbacks.submit 排队桥。
        self._write_queue: deque[Any] = deque()
        self._write_consumer: asyncio.Task | None = None
        # prepare() 是否走完；check 未通过或跳过时收尾据此跳过资源清理。
        self.prepared = False
        # check 判为跳过时的原因：跳过不走异常路径，主流程与收尾据此提前返回。
        self._skipped_reason: str | None = None
        self._attempt_start_ns: int | None = None
        self._attempt_screenshot_paths: list[Path] = []
        # 失败日志包：MXU 每次启动都会清空 debug/（开启日志包时由 set_maaend 强制打开），
        # 所以取证时机只能是「一次尝试结束、MXU 已退出、下一次启动之前」。用启动次数与
        # 已归档次数比对判断是否还有未归档的现场，重复调用只会等同一个打包作业。
        self._mxu_launch_count = 0
        self._archived_launch_count = 0
        self._bundle_job: asyncio.Task | None = None
        # 打包失败过就不再强制 MXU 清日志：宁可下一轮日志混一点，也要留下现场再试一次。
        self._bundle_failed = False
        self._failure_capture = FailureCapture(stopped=lambda: self.stopped_manually)
        if config is None:
            raise ValueError("执行器未收到已锁账号配置")
        self.cur_user_item = user
        self.cur_user_uid = uuid.UUID(user.info.user_id)
        self.cur_user_config = config
        self.check_result = "-"
        self.account_switch_task_name = ""
        self.color_match_failed_message: str | None = None
        self._cloud_shell_binding: CloudShellBinding | None = None
        self._cloud_web_login_required = False
        self._cloud_web_login_log: CloudWebLoginLog | None = None
        self._cloud_web_login_text = ""
        self.retryable = True
        self.update_failed: bool = False
        self.game_start_attempted = False
        self.device_close_pending = False
        self.keeps_game_on_finish = False
        # 账号级「节点详情推送」开关（notify.push_log_mode），prepare 时按配置启用
        self.push_log_enabled = False
        self.inventory_status_messages: set[str] = set()
        self.reward_item_labels: dict[str, str] = {}
        # 当前运行阶段（送货/日常/自动采集）。名字不能与基类的 mode 撞车：
        # 那个类属性是 TaskMode 枚举，实例属性会把它遮成阶段字符串。
        self.stage = "Routine"
        self.completed_phases: dict[str, bool] = {
            mode: False for mode in MAAEND_RUN_MOOD_BOOK
        }
        self.task_dict: dict[str, dict[str, bool]] | None = None
        self.task_name_map: dict[str, str] = {}
        self.unique_task: dict[str, str] = {}
        self.maaend_config_file: Path | None = None
        self.maaend_root_path: Path | None = None
        # 一轮运行内 check/prepare 会多次读同一份 mxu-MaaEnd.json，按文件签名缓存解析结果
        self._source_tasks_cache: (
            tuple[tuple, list[dict[str, object]] | None] | None
        ) = None
        self.first_run_mode: str | None = None
        # 在首阶段预任务执行前读取，后续阶段复用同一份游戏显示设置。
        self.launcher_game_setting_options: dict[str, Any] = {}
        self.curdate = datetime.now(tz=UTC4).strftime("%Y-%m-%d")
        self._plan_run_at: datetime | None = None
        self.auto_collect_run_at: datetime | None = None
        self.auto_collect_routes: dict[str, list[str]] = {}

    # ── 旧基类兼容的少量能力（新基类不提供，收在本执行器内）────────────────

    @property
    def stopped_manually(self) -> bool:
        """本次运行是否已被用户/调度停止：新树用 TaskBase.cancelled 表达。"""
        return self.cancelled or self.task_info.info.status == "cancelled"

    def is_log_stalled(
        self, latest_time: object, minutes: float, key: str = "default"
    ) -> bool:
        """按观察键判断日志是否连续 minutes 分钟没有推进。"""
        now = monotonic()
        previous, since = self._log_progress.get(key, (None, now))
        if previous != latest_time:
            since = now
        self._log_progress[key] = (latest_time, since)
        return now - since > minutes * 60

    def _submit(self, coroutine) -> None:
        """把后台写入排进当前执行协程，替代旧基类的同步回调提交桥。

        旧基类用 callbacks.submit 把协程排队、再由独立消费者落盘；本执行器
        与其写入发生在同一事件循环，直接建任务即可，句柄在此统一等待，
        收尾前调用 _drain_writes()，避免最后一次写入丢失。
        """
        self._write_queue.append(coroutine)
        if self._write_consumer is None or self._write_consumer.done():
            self._write_consumer = asyncio.create_task(self._consume_writes())

    async def _consume_writes(self) -> None:
        """单消费者顺序落盘；与旧基类的回调桥一致，写入失败只记日志。"""
        try:
            while self._write_queue:
                coroutine = self._write_queue.popleft()
                try:
                    await coroutine
                except Exception as error:
                    logger.opt(exception=error).warning("后台写入失败")
        finally:
            while self._write_queue:
                self._write_queue.popleft().close()

    async def _drain_writes(self) -> None:
        """等待队列消费完；写入自身失败不改变业务结论。"""
        while (task := self._write_consumer) is not None:
            try:
                # 停止任务时也要留住已经排队的更新记录，账号收尾会等它们写完。
                await asyncio.shield(task)
            finally:
                if task.done() and self._write_consumer is task:
                    self._write_consumer = None

    async def run_user_scripts_before(self) -> None:
        """执行账号级任务前脚本；每账号一次，先于全部重试。"""
        self._user_scripts_started = True
        if self.cur_user_config.info.if_script_before_task:
            await execute_script_task(
                self.cur_user_config.info.script_before_task, "脚本前任务"
            )

    async def run_user_scripts_after(self) -> None:
        """执行账号级任务后脚本；前置未执行过时跳过，保证成对且只一次。"""
        if not self._user_scripts_started:
            return
        self._user_scripts_started = False
        if self.cur_user_config.info.if_script_after_task:
            try:
                await execute_script_task(
                    self.cur_user_config.info.script_after_task, "脚本后任务"
                )
            except Exception as error:
                message = f"账号任务后脚本执行失败：{error}"
                logger.opt(exception=True).warning(message)
                logs = self.cur_user_item.iter_history_logs()
                if logs:
                    await logs[-1][1].append_content(message + "\n")

    def _append_push_log(self, log_type: str, text: str, ts: float) -> None:
        """登记一条节点详情素材；汇总与交付由收尾报告按 push_log 读取。"""
        if self.push_log_mode == "关闭":
            return
        self.push_log.append((log_type, text, ts))

    @property
    def _cloud_web(self) -> bool:
        return self.script_config.Game.ControllerType == CLOUD_WEB_CONTROLLER

    async def _cloud_shell_action[T](
        self, action: str, handler: Callable[..., T], **arguments: Any
    ) -> T:
        root = self.maaend_root_path
        assert root is not None
        return await asyncio.to_thread(handler, root, **arguments)

    async def _find_cloud_shell(self) -> CloudShellWindow | None:
        return await self._cloud_shell_action("find", find_cloud_shell)

    async def _launch_cloud_shell(self, resource_name: str) -> None:
        """先执行上游启动预任务，MaaEnd 随后按本轮指定的标题连接。"""
        root = self.maaend_root_path
        assert root is not None
        interface = load_interface_model(root)
        controller = next(
            (
                item
                for item in interface.controller
                if item.name == CLOUD_WEB_CONTROLLER
            ),
            None,
        )
        if controller is None:
            raise RuntimeError("当前 MaaEnd 缺少 CloudWeb 控制器")
        plans = build_pretask_plans(
            base_dir=root,
            interface_model=interface,
            controller=controller,
            resource=select_resource(interface, resource_name, controller),
            selected_ids=[_CLOUD_WEB_LAUNCH_TASK],
            task_options={},
            i18n_mapping={},
        )
        if not plans:
            raise RuntimeError("当前 MaaEnd 缺少可用的网页外壳启动预任务")

        manager = ProcessManager()
        try:
            async with asyncio.timeout(330):
                await manager.open_process(
                    plans[0].executable,
                    *plans[0].args,
                    cwd=root,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                    owned=False,
                )
                process = manager.launched_process
                if process is None:
                    raise RuntimeError("无法启动 MaaEnd 网页外壳的预任务")
                output, _ = await process.communicate()
                code = process.returncode
        except TimeoutError as exc:
            raise RuntimeError("等待云终末地网页外壳启动超时") from exc
        finally:
            await manager.kill()
        if code != 0:
            logger.error(
                f"MaaEnd 云网页启动预任务失败：{output.decode(errors='replace')}"
            )
            raise RuntimeError(
                "云终末地网页外壳启动失败，请检查 WebView2 运行时和 MaaEnd 的 debug/cloud-shell.log"
            )

    async def _prepare_cloud_web_window(self, instance: dict[str, Any]) -> None:
        """给已核对的窗口设置本轮标题，将这个标题交给 MXU 精确匹配。"""
        await self._release_cloud_shell_title()
        point(self, "start_game")
        window = await self._find_cloud_shell()
        if window is None:
            await self._launch_cloud_shell(instance.get("resourceName") or "")
            window = await self._find_cloud_shell()
        if window is None:
            raise RuntimeError("找不到当前 MaaEnd 安装的云终末地网页外壳窗口")

        self.game_start_attempted = True
        title = f"MaaEnd CloudShell [AUTO-MAS {uuid.uuid4().hex}]"
        binding = asyncio.create_task(
            self._cloud_shell_action(
                "bind", bind_cloud_shell, window=window, title=title
            )
        )
        try:
            self._cloud_shell_binding = await asyncio.shield(binding)
        except asyncio.CancelledError:
            # 窗口操作可能已经发出。等结果回来，交给收尾恢复标题。
            await asyncio.gather(binding, return_exceptions=True)
            if not binding.cancelled() and binding.exception() is None:
                self._cloud_shell_binding = binding.result()
            raise
        # 这个窗口退出时，其他安装的壳不会匹配到本次的专用标题。
        instance["savedDevice"] = {"windowName": self._cloud_shell_binding["title"]}

    async def _release_cloud_shell_title(self) -> None:
        binding = self._cloud_shell_binding
        if binding is None:
            return
        self._cloud_shell_binding = None
        try:
            await self._cloud_shell_action(
                "restore", restore_cloud_shell_title, binding=binding
            )
        except (OSError, RuntimeError) as error:
            logger.warning(f"恢复云终末地网页外壳标题失败：{error}")

    async def _close_cloud_shell(self) -> bool:
        binding = self._cloud_shell_binding
        if binding is None or self._cloud_web_login_required:
            return True
        point(self, "stop_game")
        try:
            closed = await self._cloud_shell_action(
                "close", close_cloud_shell, window=binding["window"]
            )
        except (OSError, RuntimeError) as error:
            logger.warning(f"关闭云终末地网页外壳失败：{error}")
            closed = False
        if not closed:
            try:
                closed = await self._find_cloud_shell() is None
            except (OSError, RuntimeError):
                pass
        if closed:
            self._cloud_shell_binding = None
        else:
            message = "未能确认云终末地网页外壳已退出，请检查壳窗口"
            logger.warning(message)
            await push_dispatch_log(self.script_info, message)
        return closed

    def _cloud_web_tasks(self, *, resource_name: str | None = None) -> set[str]:
        root = self._maaend_root_path()
        if root is None:
            raise ValueError("MaaEnd 路径未配置")
        loader = MaaEndResourceLoader.get_loaded(root)
        return (
            set(
                loader.task_names_for_controller(
                    CLOUD_WEB_CONTROLLER, resource_name=resource_name
                )
            )
            - _CLOUD_WEB_UNMANAGED_TASKS
        )

    async def _start_game(self):
        from .config.binding import compatible

        if self.device:
            entry = self.device.control.config
            if not compatible(self.script_config.Game.ControllerType, entry):
                raise ValueError("所选游戏设备与当前控制器不匹配")
            await self.device.open()
            expected = entry.info.path
        else:
            expected = None
            if not await asyncio.to_thread(_pc_client, None):
                await self._native_launch()
        target = await asyncio.to_thread(_pc_client, expected)
        if not target:
            raise RuntimeError("启动入口已返回，当前会话未找到终末地客户端")
        await wait_process_window_ready(target, int(self.script_config.Game.WaitTime))
        return target

    async def _native_launch(self):
        task_name = _MAAEND_LAUNCH_GAME_PRETASK
        interface = load_interface_model(self.maaend_root_path)
        controller_name = str(self.script_config.Game.ControllerType)
        controller = next(
            (item for item in interface.controller if item.name == controller_name),
            None,
        )
        if controller is None:
            raise RuntimeError(
                f"MaaEnd 控制器 {controller_name} 在当前资源中不存在，请重新配置 MaaEnd"
            )
        resource = select_resource(interface, "", controller)
        skipped: list[str] = []
        # 复用现有 MXU 选项转换与 PI 预任务命令解析，不复制上游显示设置逻辑。
        setting_options = self.launcher_game_setting_options.copy()
        server = self.cur_user_config.info.server
        setting_options["LaunchGamePCRegion"] = {
            "type": "select",
            "value": "CN" if server == "官服" else server,
        }
        values = _mxu_option_values(
            setting_options,
            build_task_option_maps(interface)[task_name],
            "游戏启动设置",
            _Labels(interface, None),
            skipped,
        )
        if skipped:
            raise ValueError(
                f"游戏启动设置已失效，请重新配置 MaaEnd: {'、'.join(skipped)}"
            )
        options = normalize_task_options_by_task(
            {task_name: values},
            [task_name],
            interface,
            controller_name=controller.name,
            resource_name=resource.name,
        )
        plans = build_pretask_plans(
            base_dir=self.maaend_root_path,
            interface_model=interface,
            controller=controller,
            resource=resource,
            selected_ids=[task_name],
            task_options=options,
            i18n_mapping={},
        )
        if not plans:
            raise RuntimeError(
                "当前 MaaEnd 不支持此控制器的游戏启动设置，请更新 MaaEnd"
            )

        plan = plans[0]
        await push_dispatch_log(self.script_info, "正在由 MaaEnd 启动游戏...")
        try:
            result = await ProcessRunner.run_process(
                plan.executable,
                *plan.args,
                cwd=self.maaend_root_path,
                timeout=self.script_config.Run.HardTimeLimit * 60,
                kill_tree_on_cancel=True,
            )
        except asyncio.TimeoutError as error:
            raise RuntimeError("MaaEnd 原生启动超过账号运行时限") from error
        except FileNotFoundError as error:
            raise RuntimeError(
                "MaaEnd 启动组件或安装目录不存在。请检查 MaaEnd 路径及安装文件是否完整。"
            ) from error
        except PermissionError as error:
            raise RuntimeError(
                "无法运行 MaaEnd 启动组件，访问被拒绝。请检查文件权限，以及 MAS 与 MaaEnd 的运行权限是否一致。"
            ) from error
        if result.returncode != 0:
            logger.error(
                f"MaaEnd 预任务 {task_name} 执行失败: {result.failure_detail()}"
            )
            raise RuntimeError(
                _describe_maaend_pretask_failure(
                    task_name,
                    output=f"{result.stdout}\n{result.stderr}",
                    returncode=result.returncode,
                )
            )

    async def main_task(self) -> None:
        """单账号总时限：涵盖等待与全部重试，超时按异常收尾并保留原因。

        旧基类 ScriptAutoProxyBase 在框架层做了同样的保护；插件执行器各自负责，
        这里按 SRC 适配器的写法包住 check/prepare/main_logic 全过程。
        """

        limit = self.script_config.Run.HardTimeLimit
        deadline = asyncio.timeout(limit * 60)
        try:
            async with deadline:
                await super().main_task()
        except TimeoutError:
            # 脚本内部抛的 TimeoutError 继续走原异常流程。
            if not deadline.expired():
                raise
            # 与旧基类一致：超时按账号异常收口并保留原因，不抛异常打乱收尾。
            message = f"运行超过 {limit:g} 分钟，已终止"
            user = self.cur_user_item
            await user.set_state(status="异常")
            if user.log_record:
                record = user.log_record[max(user.log_record)]
            else:
                record = await user.add_log_record(
                    datetime.now().astimezone(), LogRecord()
                )
            await record.set_state(status=message)
            await record.append_content(message)
            await self.script_info.set_log(f"{message}\n正在中止相关程序")
            logger.warning(f"{self.script_info.name} - {user.name}: {message}")

    _effective_task: _EffectiveTask | None = None

    @property
    def effective_task(self) -> MaaEndUserConfig.TaskFields:
        return self._effective_task or self.cur_user_config.Task

    @property
    def effective_sanity_strategy(self) -> str:
        if self._effective_task is None:
            return self.cur_user_config.info.sanity_strategy
        return self._effective_task.sanity_strategy

    async def check(self) -> str | None:
        """检查运行条件；返回原因表示本次不运行，跳过单独记结论。

        L4 约定：返回空值表示可以继续；返回文本会由基类记异常并送通知，
        因此「跳过」不能走返回值——那会被改写成异常。跳过时只把账号记为
        跳过并写一条日志记录，主流程与收尾按 _skipped_reason 提前返回。
        """

        self._plan_run_at = datetime.now(tz=UTC4)
        await self._reset_daily_proxy_state()

        # 单独运行脚本是用户主动指定的一次性运行，不受单日代理次数上限约束
        if (
            self.task_info.is_queue_task
            and self.script_config.Run.ProxyTimesLimit != 0
            and (
                self.cur_user_config.Data.ProxyTimes
                >= self.script_config.Run.ProxyTimesLimit
            )
        ):
            await self._skip_account("今日代理次数已达上限, 跳过该账号")
            return None

        account_id = str(self.cur_user_config.info.id).strip()
        if self._cloud_web and account_id:
            return await self._reject_account(
                "云终末地网页端使用壳窗口当前登录的账号，请清空托管账号 ID 后重试"
            )
        from .config.binding import ANDROID, PC, validate_device
        from .tools.account_switch import switch_options

        controller = self.script_config.Game.ControllerType
        if controller not in (PC, *ANDROID, CLOUD_WEB_CONTROLLER):
            return await self._reject_account("请重新选择 MaaEnd 控制器")
        root = self._maaend_root_path()
        if not root:
            return await self._reject_account("MaaEnd 路径未配置")
        try:
            loader = MaaEndResourceLoader.get_loaded(root)
            switch_options(account_id, controller, root)
            if not self._cloud_web:
                validate_device(self.script_config, self.cur_user_config, self.device)
            if (
                self.device is None
                and controller == PC
                and controller not in loader.pretask_controllers(_LAUNCH_GAME_PC)
            ):
                raise ValueError("当前 MaaEnd 未提供该控制器的 LaunchGamePC 前置")
        except ValueError as error:
            return await self._reject_account(str(error))

        config_base = maaend_config_base(self.cur_user_config.info.mode)
        if config_base == CONFIG_BASE_NATIVE:
            config_file = (
                Path.cwd() / f"data/{self.script_info.script_id}/Temp/mxu-MaaEnd.json"
            )
        else:
            config_file = (
                maaend_mas_config_dir(
                    self.script_info.script_id,
                    str(self.cur_user_uid),
                    config_base,
                )
                / "mxu-MaaEnd.json"
            )
        self.maaend_config_file = config_file
        if not config_file.exists():
            await self.cur_user_item.set_state(status="异常")
            return await self._reject_account(
                "未找到 MaaEnd 配置文件, 请先完成「MaaEnd 配置」步骤"
            )

        # 快照不绑定账号，后续 commit 不会写回按日覆写项。
        account = self.cur_user_config
        values = account.Task.model_dump()
        values["sanity_strategy"] = account.info.sanity_strategy
        self._effective_task = _EffectiveTask.model_construct(
            **(values | account.get_effective_day_overrides(self._plan_run_at))
        )
        if self.cur_user_config.info.if_quick_config:
            self._prepare_auto_collect_routes()
            daily_once_skip_reason = self._daily_once_skip_reason()
            if daily_once_skip_reason is not None:
                await self._skip_account(daily_once_skip_reason)
                return None

        self.check_result = "Pass"
        return None

    async def _reset_daily_proxy_state(self) -> None:
        """跨日时清零本日代理次数；代理上限与每日一次任务都按东四区日期算。"""
        self.curdate = self._plan_run_at.strftime("%Y-%m-%d")
        if self.cur_user_config.Data.LastProxyDate.strftime("%Y-%m-%d") == self.curdate:
            return
        self.cur_user_config.Data.LastProxyDate = self._plan_run_at
        await self.cur_user_config.commit()
        self.cur_user_config.Data.ProxyTimes = 0
        await self.cur_user_config.commit()

    async def _skip_account(self, reason: str) -> None:
        """把本次账号记为跳过：写状态、日志记录与流程日志，主流程不再继续。"""
        self._skipped_reason = reason
        self.check_result = reason
        await self.cur_user_item.set_state(status="跳过")
        await self.cur_user_item.add_log_record(
            datetime.now().astimezone(), LogRecord(status=reason)
        )
        message = f"账号 {self.cur_user_item.name} 检查未通过: {reason}"
        await self.script_info.set_log(message)
        logger.info(message)

    async def _reject_account(self, reason: str) -> str:
        """记录拒绝运行的原因并返回给基类，账号状态由调用方先写成异常。

        与旧实现一致：账号日志里留一条本轮结论，并向任务推一条 error 通知；
        返回原因只是让基类停下本次账号，重复的通知由 ``on_crash`` 拦掉。
        """
        self.check_result = reason
        await self.cur_user_item.add_log_record(
            datetime.now().astimezone(), LogRecord(status=reason)
        )
        message = f"账号 {self.cur_user_item.name} 检查未通过: {reason}"
        await self.script_info.set_log(message)
        logger.warning(message)
        await Publisher.send(
            id=self.task_info.task_id,
            type="task.notice",
            data=WSTaskNoticeData(
                sourceScriptType="MaaEnd", level="error", message=message
            ),
        )
        return reason

    def _prepare_auto_collect_routes(self) -> None:
        """按当前日期准备自动采集路线。"""

        self.auto_collect_routes = {}
        self.auto_collect_run_at = None
        if (
            not self.cur_user_config.info.if_quick_config
            or not self.effective_task.IfAutoCollect
        ):
            return
        if self._cloud_web and MAAEND_AUTO_COLLECT_TASK not in self._cloud_web_tasks():
            return
        root_path = self._maaend_root_path()
        if root_path is None:
            raise ValueError("MaaEnd 路径未配置")
        groups = get_loaded_maaend_options(root_path)["autoCollectGroups"]
        if not groups:
            raise ValueError("MaaEnd 自动采集路线读取失败，请检查安装资源")
        auto_collect_mode = self.effective_task.AutoCollectMode
        self.auto_collect_run_at = self._plan_run_at or datetime.now(tz=UTC4)
        self.auto_collect_routes = _select_auto_collect_routes(
            auto_collect_mode,
            {
                key: getattr(self.effective_task, key)
                for key in ("AutoCollectRoutes", "AutoCollectCommonRoutes")
            },
            groups,
            self.auto_collect_run_at,
        )

    def _daily_once_task_names(self) -> set[str]:
        # 独立送货、采集阶段固定每日一次，日常任务仍由用户选择。
        return {
            MAAEND_DELIVERY_TASK,
            MAAEND_AUTO_COLLECT_TASK,
            *_load_json_list(self.effective_task.DailyOnceTasks),
        }

    def _daily_task_records(self) -> dict[str, str]:
        raw_records = _load_json_dict(self.cur_user_config.Data.PeriodTaskRecords)
        daily_records = raw_records.get("daily", {})
        if not isinstance(daily_records, dict):
            return {}
        return {
            str(task_name): str(period_key)
            for task_name, period_key in daily_records.items()
            if str(task_name).strip() and str(period_key).strip()
        }

    def _daily_once_task_done(self, task_name: object) -> bool:
        """判断任务是否已在当天正常完成。"""

        name = str(task_name)
        selected_tasks = self._daily_once_task_names()
        if name not in selected_tasks:
            return False
        return self._daily_task_records().get(name) == self.curdate

    def _quick_sanity_task_enabled(self, task_name: str) -> bool:
        """分别读取协议空间与基质开关，轮换计划只影响对应任务。"""
        if task_name == "AutoEssence":
            return self.effective_task.IfAutoEssence and (
                self.cur_user_config.info.auto_essence_mode == "Native"
                or self.cur_user_config.get_effective_essence_task_key(
                    self._plan_run_at
                )
                is not None
            )
        if not self.effective_task.IfProtocolSpace:
            return False
        if self.effective_sanity_strategy != "MAS":
            return True
        key, _ = self.cur_user_config.get_effective_sanity_task_key(self._plan_run_at)
        return key["SanityTaskType"] != "Essence"

    async def _mark_daily_once_tasks_completed(
        self, completed_task_names: set[str]
    ) -> None:
        """记录当天已正常完成的每日一次任务。"""

        selected_tasks = self._daily_once_task_names()
        if not selected_tasks or not completed_task_names:
            return

        records_data = _load_json_dict(self.cur_user_config.Data.PeriodTaskRecords)
        records = self._daily_task_records()
        changed = False
        for task_name in completed_task_names:
            keys = {str(task_name)}
            for key in keys.intersection(selected_tasks):
                if records.get(key) != self.curdate:
                    records[key] = self.curdate
                    changed = True

        if changed:
            records_data["daily"] = records
            self.cur_user_config.Data.PeriodTaskRecords = json.dumps(
                records_data, ensure_ascii=False
            )
            await self.cur_user_config.commit()

    def _daily_once_skip_reason(self) -> str | None:
        """判断当前账号是否所有阶段都因每日一次规则而无需启动。"""

        mode_results = [self._mode_skip_reason(mode) for mode in MAAEND_RUN_MOOD_BOOK]
        if any(reason is None or missing for reason, missing in mode_results):
            return None
        daily_once_done = self._daily_once_task_done
        if not any(
            daily_once_done(task_name) for task_name in self._daily_once_task_names()
        ):
            return None
        return "每日仅执行一次的任务今日已完成，跳过该账号"

    async def prepare(self):
        """装配本轮进程管理、日志监看与阶段计划；check 判为跳过时不准备。"""

        if self._skipped_reason is not None:
            return

        self.maaend_process_manager = ProcessManager()
        self.wait_event = asyncio.Event()
        self.user_start_time = datetime.now()
        self.log_start_time = datetime.now().astimezone()

        # ── 推送详情开关（在专项侧，不在 log_box）：关闭时不创建采集会话 ──
        # 该账号 push_log 保持为空，报告聚合自然只有结果行
        self.push_log_mode = self.cur_user_config.notify.push_log_mode
        self.push_log_enabled = self.push_log_mode != "关闭"

        maaend_root_path = self.script_config.Info.Path
        if maaend_root_path is None:
            raise ValueError("Path未配置，请检查路径设置")
        self.maaend_root_path = maaend_root_path
        self.maaend_exe_path = self.maaend_root_path / "MaaEnd.exe"
        self.maaend_set_path = self.maaend_root_path / "config"
        self.maaend_log_path = self.maaend_root_path / "debug/maa.log"

        self.maaend_log_monitor = LogMonitor(
            (1, 23), "%Y-%m-%d %H:%M:%S.%f", self.check_log
        )

        if not self.cur_user_config.info.if_quick_config:
            self.first_run_mode = "Routine"
            self.completed_phases = {
                mode: mode != "Routine" for mode in MAAEND_RUN_MOOD_BOOK
            }
            self.prepared = True
            return

        self._prepare_auto_collect_routes()
        await self._refresh_stage_plan(list(MAAEND_RUN_MOOD_BOOK))
        self.prepared = True

    async def _refresh_stage_plan(self, modes: list[str]) -> None:
        """重新评估指定的未完成阶段，保留已执行首阶段的前置任务身份。"""
        first_run_completed = (
            self.first_run_mode is not None
            and self.completed_phases[self.first_run_mode]
        )
        mode_skip_reasons: dict[str, str] = {}
        missing_task_modes: list[str] = []
        for mode in modes:
            reason, missing_task = self._mode_skip_reason(mode)
            self.completed_phases[mode] = reason is not None
            if reason is None:
                continue
            mode_skip_reasons[mode] = reason
            if missing_task:
                missing_task_modes.append(mode)
        if not first_run_completed:
            self.first_run_mode = next(
                (
                    mode
                    for mode in MAAEND_RUN_MOOD_BOOK
                    if not self.completed_phases[mode]
                ),
                None,
            )
        for mode, reason in mode_skip_reasons.items():
            logger.info(
                f"账号 {self.cur_user_item.name} 跳过{MAAEND_RUN_MOOD_BOOK[mode]}阶段: {reason}"
            )
        for mode in missing_task_modes:
            await Publisher.send(
                id=self.task_info.task_id,
                type="task.notice",
                data=WSTaskNoticeData(
                    sourceScriptType="MaaEnd",
                    level="warning",
                    message=(
                        f"账号 {self.cur_user_item.name} 当前 MaaEnd 配置中不存在"
                        f"{MAAEND_RUN_MOOD_BOOK[mode]}阶段所需任务，已跳过该阶段，"
                        "请在 MaaEnd 中添加并启用对应任务"
                    ),
                ),
            )

    def _source_maaend_tasks(self) -> list[dict[str, object]] | None:
        """读取当前账号所选 MaaEnd 实例的任务列表（文件未变时复用上次解析结果）。"""

        if self.maaend_config_file is None:
            return None
        try:
            stat = self.maaend_config_file.stat()
            signature = (str(self.maaend_config_file), stat.st_mtime_ns, stat.st_size)
        except OSError:
            return None
        if (
            self._source_tasks_cache is not None
            and self._source_tasks_cache[0] == signature
        ):
            return self._source_tasks_cache[1]
        tasks = self._parse_source_maaend_tasks()
        self._source_tasks_cache = (signature, tasks)
        return tasks

    def _parse_source_maaend_tasks(self) -> list[dict[str, object]] | None:
        if self.maaend_config_file is None:
            return None
        try:
            source_config = _utils_io.read_file(self.maaend_config_file)
        except (OSError, TypeError, ValueError):
            return None
        if not isinstance(source_config, dict):
            return None

        instances = source_config.get("instances")
        if not isinstance(instances, list) or not instances:
            return None

        selected_instance = None
        for instance in instances:
            if not isinstance(instance, dict):
                continue
            if instance.get("id") == "automas" or instance.get("name") == "AUTO-MAS":
                selected_instance = instance
                break
            if instance.get("id") == source_config.get("lastActiveInstanceId"):
                selected_instance = instance
                break
        if selected_instance is None:
            selected_instance = instances[0]
        tasks = selected_instance.get("tasks")
        if not isinstance(tasks, list):
            return None
        result = [task for task in tasks if isinstance(task, dict)]
        self._drop_removed_medication_task(result)
        if self._cloud_web:
            supported = self._cloud_web_tasks(
                resource_name=selected_instance.get("resourceName") or None
            )
            return [task for task in result if str(task.get("taskName")) in supported]
        # 配置副本可能仍保留新版已移除的任务，阶段计划按当前 PI 声明判断。
        return [
            task
            for task in result
            if str(task.get("taskName", "")).startswith("__MXU_")
            or self._maaend_task_supported(str(task.get("taskName", ""))) is not False
        ]

    def _quick_config_base_skip_reason(self, mode: str) -> tuple[str | None, bool]:
        """覆写常规配置下按 MAS 任务开关与 MaaEnd 配置判断阶段是否可执行。"""

        if mode == "Delivery":
            if not self.effective_task.IfSeizeDeliveryJobs:
                return "覆写常规配置未开启抢委托送货", False
            task_name = MAAEND_DELIVERY_TASK
            task_label = "抢委托送货"
        elif mode == "AutoCollect":
            if not self.effective_task.IfAutoCollect:
                return "覆写常规配置未开启自动采集", False
            if not any(self.auto_collect_routes.values()):
                return "今日采集周期无待执行路线", False
            task_name = MAAEND_AUTO_COLLECT_TASK
            task_label = "自动采集"
        else:
            tasks = self._source_maaend_tasks()
            for name in _MAAEND_SANITY_TASK_NAMES:
                if not self._quick_sanity_task_enabled(
                    name
                ) or self._daily_once_task_done(name):
                    continue
                native = (
                    self.effective_sanity_strategy == "Native"
                    if name == "ProtocolSpace"
                    else self.cur_user_config.info.auto_essence_mode == "Native"
                )
                if not native:
                    if self._maaend_task_supported(name) is not False:
                        return None, False
                elif tasks is None or any(
                    task.get("taskName") == name and task.get("enabled", False)
                    for task in tasks
                ):
                    return None, False
            if tasks is None:
                if any(
                    getattr(self.effective_task, f"If{name}")
                    and not self._daily_once_task_done(name)
                    for name in MAAEND_TASKS
                ):
                    return None, False
                return "覆写常规配置未开启任何日常任务", False
            for task in tasks:
                task_name = str(task.get("taskName", ""))
                if (
                    task_name == _MAAEND_ANDROID_OPEN_GAME_TASK
                    and str(self.script_config.Game.ControllerType) == "CloudADB"
                ):
                    continue
                if task_name.startswith("__MXU_") or task_name in {
                    _MAAEND_ACCOUNT_SWITCH_TASK,
                    _MAAEND_CLOSE_GAME_TASK,
                    MAAEND_DELIVERY_TASK,
                    MAAEND_AUTO_COLLECT_TASK,
                    *_MAAEND_SANITY_TASK_NAMES,
                }:
                    continue
                enabled = (
                    getattr(self.effective_task, f"If{task_name}")
                    if task_name in MAAEND_TASKS
                    else task.get("enabled", False)
                )
                if enabled and not self._daily_once_task_done(task_name):
                    return None, False
            return "MaaEnd 配置中没有可执行的日常任务", False

        if self._daily_once_task_done(task_name):
            return f"{task_label}任务今日已完成", False

        tasks = self._source_maaend_tasks()
        if tasks is None:
            return None, False
        if not any(str(task.get("taskName", "")) == task_name for task in tasks):
            return f"MaaEnd 配置中不存在{task_label}任务", True
        return None, False

    def _mode_skip_reason(self, mode: str) -> tuple[str | None, bool]:
        """判断某阶段是否无可执行任务，空阶段直接视为完成。

        Args:
            mode (str): MaaEnd 运行阶段。

        Returns:
            tuple[str | None, bool]: 跳过原因（None 表示该阶段有任务可执行），
                以及是否因阶段任务在 MaaEnd 配置中不存在导致跳过。
        """

        return self._quick_config_base_skip_reason(mode)

    async def _wait_maaend_stage(self, log_offsets: dict[Path, int]) -> None:
        """等待日志结果、进程退出或 MXU 队列结束，兜底完成后未退出的进程。"""
        process = self.maaend_process_manager.launched_process
        if process is None:
            await self.cur_user_log.set_state(status="MaaEnd 未启动可监控的进程")
            return

        async def wait_exit() -> None:
            # Process.wait() 也可能等待管道关闭；returncode 独立反映主进程退出。
            while process.returncode is None:
                await asyncio.sleep(0.2)

        async def wait_completed() -> None:
            # 与更新接管独立消费偏移，不能吃掉首阶段的下载记录。
            offsets = log_offsets.copy()
            while True:
                lines = await asyncio.to_thread(
                    read_new_mxu_logs, self.maaend_root_path, offsets
                )
                if any(_MXU_TASKS_COMPLETED.search(line) for line in lines):
                    return
                await asyncio.sleep(0.5)

        async def wait_launch_failure() -> str:
            # MXU 不透传前置程序输出，由 MAS 启动入口回传自己的启动结果。
            while True:
                if self._cloud_web:
                    login_log = self._cloud_web_login_log
                    if login_log and await asyncio.to_thread(login_log.login_required):
                        self._cloud_web_login_required = True
                        self.retryable = False
                        return _CLOUD_WEB_LOGIN_MESSAGE
                await asyncio.sleep(0.5)

        await self.maaend_log_monitor.start_monitor_process(process, "stdout")
        monitor = self.maaend_log_monitor.task
        exit_task = asyncio.create_task(wait_exit())
        result_task = asyncio.create_task(self.wait_event.wait())
        completed_task = asyncio.create_task(wait_completed())
        launch_task = asyncio.create_task(wait_launch_failure())
        try:
            waiting = {monitor, exit_task, result_task, completed_task, launch_task}
            while True:
                done, _ = await asyncio.wait(
                    waiting, return_when=asyncio.FIRST_COMPLETED
                )
                if completed_task in done and completed_task.exception():
                    logger.warning(
                        f"MXU 队列结束日志读取失败，继续等待进程或超时: "
                        f"{completed_task.exception()}"
                    )
                    waiting.remove(completed_task)
                    done.remove(completed_task)
                if done:
                    break
            queue_completed = completed_task in done
            if exit_task in done or queue_completed:
                if queue_completed:
                    logger.info("MXU 已报告本轮队列结束，正在收齐任务日志")
                else:
                    logger.info(f"MaaEnd 主进程已退出，退出码: {process.returncode}")
                # 消费已经写入管道的尾部日志，但不无限等待继承管道的子进程。
                if not monitor.done():
                    try:
                        await asyncio.wait_for(asyncio.shield(monitor), timeout=2)
                    except asyncio.TimeoutError:
                        pass
                    except Exception as error:
                        logger.warning(f"MaaEnd 日志读取失败: {error}")
            if launch_task in done:
                error = launch_task.exception() or launch_task.result()
                logger.error(f"终末地启动失败: {error}")
                if self._cloud_web:
                    await self.maaend_log_monitor.stop()
                    await self.cur_user_log.set_state(
                        status=str(error),
                        content=[*self.maaend_log_monitor.log_contents, f"{error}\n"],
                    )
                else:
                    await self.cur_user_log.set_state(status=f"游戏启动失败: {error}")
            elif monitor.done() and not monitor.cancelled() and monitor.exception():
                logger.warning(f"MaaEnd 日志读取失败: {monitor.exception()}")
                await self.cur_user_log.set_state(status="MaaEnd 日志读取失败")
            elif exit_task in done or monitor.done() or queue_completed:
                await self.maaend_log_monitor.stop()
                await self.check_log(
                    self.maaend_log_monitor.log_contents,
                    self.maaend_log_monitor.latest_time,
                    if_stream_end=True,
                )
            if queue_completed and process.returncode is None:
                # 队列结束不代表成功；先解析结果，再关掉挂起进程，避免更新接管继续等它。
                logger.warning("MaaEnd 队列已结束但进程未退出，正在中止脚本进程")
                await self.maaend_process_manager.kill()
        finally:
            exit_task.cancel()
            result_task.cancel()
            completed_task.cancel()
            launch_task.cancel()
            await asyncio.gather(
                exit_task,
                result_task,
                completed_task,
                launch_task,
                return_exceptions=True,
            )
            await self.maaend_log_monitor.stop()

    async def _update_after_first_stage(
        self, log_offsets: dict[Path, int], *, stage_label: str
    ) -> None:
        """按首阶段的下载记录更新，独立记录结果并保留已完成任务。"""
        root_path = self.maaend_exe_path.parent
        update_log: LogRecord | None = None
        update_seen = False

        async def before_update_session() -> bool:
            # 更新会话会重新启动 MXU：先把失败阶段的现场归档，否则「启动时清理日志」
            # 会在归档前把 debug/ 清掉。返回 False 表示现场没保存好，新会话要关掉清理。
            return await self._archive_failure_logs(label=f"{stage_label}阶段失败的")

        def after_update_session_launch() -> None:
            # 会话真的起来了才记一次启动：debug/ 从此归它，收尾据此判断要不要补归档。
            self._mxu_launch_count += 1

        def update_status(message: str) -> None:
            nonlocal update_seen
            if not update_seen:
                update_seen = True
                point(self, "script_update", key="mxu")
            user = self.cur_user_item

            async def publish():
                nonlocal update_log
                if update_log is None:
                    update_log = await user.add_log_record(
                        datetime.now().astimezone(),
                        LogRecord(phase="Update", status="MaaEnd 正在更新"),
                    )
                await update_log.append_content(message + "\n")
                await self.script_info.set_log(message)

            # 同步回调里不能 await，排进执行协程后由本方法在收尾前统一等待。
            self._submit(publish())

        try:
            version = await update_maaend_after_stage(
                root_path,
                log_offsets,
                process=self.maaend_process_manager.launched_process,
                on_status=update_status,
                on_before_session=before_update_session,
                on_session_launched=after_update_session_launch,
            )
            # 更新过程中的进度行按顺序落盘后，再判定节点结果。
            await self._drain_writes()
            if version is not None:
                await asyncio.to_thread(
                    MaaEndResourceLoader.get_cached,
                    root_path,
                    force_reload=True,
                )
                self._source_tasks_cache = None
                self._prepare_auto_collect_routes()
                modes = list(MAAEND_RUN_MOOD_BOOK)
                next_index = modes.index(self.stage) + int(
                    self.completed_phases[self.stage]
                )
                await self._refresh_stage_plan(modes[next_index:])
                self.task_dict = None
            if update_log is not None:
                await update_log.set_state(
                    status="Success!" if version is not None else "跳过更新"
                )
            if update_seen:
                point(
                    self,
                    "script_update",
                    state="skipped" if version is None else "succeeded",
                    key="mxu",
                )
        except asyncio.CancelledError:
            self.update_failed = True
            if update_seen:
                point(self, "script_update", state="cancelled", key="mxu")
            await self._drain_writes()
            if update_log is not None:
                await update_log.set_state(status="MaaEnd 更新被中止")
            raise
        except Exception as error:
            self.update_failed = True
            message = f"MaaEnd 更新失败，已停止后续任务: {error}"
            update_status(message)
            point(self, "script_update", state="failed", key="mxu")
            await self._drain_writes()
            if update_log is not None:
                await update_log.set_state(status=message)
            raise

    async def main_logic(self):
        """自动代理模式主逻辑：按阶段循环启动游戏、切号并等待 MaaEnd 结果。"""

        # check() 判为跳过时只留下跳过结论，不再准备任何运行资源。
        if self._skipped_reason is not None:
            return

        logger.info(f"开始代理账号 {self.cur_user_uid}")
        # 任务前脚本每账号一次，先于全部重试；后置脚本由收尾阶段成对执行
        await self.run_user_scripts_before()

        run_times_limit = self.script_config.Run.RunTimesLimit
        if_quick_config = self.cur_user_config.info.if_quick_config
        i = 0
        mode_order = list(MAAEND_RUN_MOOD_BOOK)
        mode_index = 0
        while mode_index < len(mode_order):
            self.stage = mode_order[mode_index]
            stage_label = (
                MAAEND_RUN_MOOD_BOOK[self.stage] if if_quick_config else "原配置"
            )
            if self.completed_phases[self.stage]:
                mode_index += 1
                i = 0
                self.task_dict = None
                continue
            if i >= run_times_limit:
                logger.warning(
                    f"账号: {self.cur_user_uid} - {stage_label}阶段重试次数已耗尽"
                )
                if self.stage == "Delivery":
                    logger.warning("抢委托送货失败，停止该账号的后续阶段")
                    break
                mode_index += 1
                i = 0
                self.task_dict = None
                continue
            i += 1
            self._replay.started = False
            self._attempt_start_ns = time_ns()
            begin_attempt(self, i, phase=self.stage)
            self._attempt_screenshot_paths.clear()
            self._failure_capture.reset()
            self.emulator_info = None
            self.retryable = True
            self._cloud_web_login_required = False
            logger.info(
                f"账号 {self.cur_user_item.name} - {stage_label}"
                f"阶段尝试次数: {i}/{run_times_limit}"
            )
            self.log_start_time = datetime.now().astimezone()
            self.cur_user_log = LogRecord(
                phase=self.stage if if_quick_config else "Source"
            )
            self.cur_user_log = await self.cur_user_item.add_log_record(
                self.log_start_time, self.cur_user_log
            )

            await self.script_info.set_log("正在启动游戏...")
            cloud_adb = str(self.script_config.Game.ControllerType) == "CloudADB"
            if cloud_adb and str(self.cur_user_config.info.id).strip():
                self.retryable = False
                await self.handle_pre_maaend_error(
                    "云终末地暂不支持自动切号，请清空账号并先登录游戏",
                    kill_game=False,
                )
                break
            # 先写入并判断本阶段任务表，设备信息只在打开模拟器后接入。
            android = self.script_config.Game.ControllerType in ("ADB", "CloudADB")
            try:
                if self.task_dict is None or not android:
                    await self.set_maaend(None)
                has_runnable_task = self._has_runnable_task(cloud_adb=cloud_adb)
                if has_runnable_task and not self._cloud_web:
                    self.game_start_attempted = True
                    self.device_close_pending = self.device is not None
                    if not android:
                        pc_target = await self._start_game()
                    elif self.device:
                        point(self, "start_game")
                        await self.device.open()
                        self.emulator_info = await self.device.control.device_info(
                            self.device.device_uid
                        )
            except Exception as e:
                await self.handle_pre_maaend_error(
                    "模拟器启动失败" if android else "游戏启动失败",
                    e,
                    kill_game=self.game_start_attempted,
                )
                continue
            if not has_runnable_task:
                self.retryable = False
                await self.handle_pre_maaend_error(
                    "MaaEnd 没有可执行任务，请检查任务配置", kill_game=False
                )
                break

            account_id = str(self.cur_user_config.info.id).strip()
            if account_id:
                logger.info(
                    f"账号 {self.cur_user_item.user_id} 将由 MAAEND 内置任务切换账号"
                )
                await self.script_info.set_log("游戏已启动，等待 MaaEnd 执行账号切换")
            else:
                logger.info(
                    f"账号 {self.cur_user_item.user_id} 未配置账号，跳过账号切换"
                )
                await self.script_info.set_log(
                    "等待 MaaEnd 启动游戏"
                    if cloud_adb or self._cloud_web
                    else "游戏已启动，未配置账号，跳过账号切换"
                )

            if android:
                await self.set_maaend(self.emulator_info)

            if not self._has_runnable_task(cloud_adb=cloud_adb):
                self.retryable = False
                await self.handle_pre_maaend_error(
                    "MaaEnd 没有可执行任务，请检查任务配置"
                )
                break

            logger.info(f"运行脚本任务: {self.maaend_exe_path}")
            # 下载与首阶段任务并行，阶段结束后才按需插入更新。
            stage_log_offsets = await asyncio.to_thread(
                snapshot_mxu_logs, self.maaend_root_path
            )
            update_log_offsets = (
                stage_log_offsets if self.stage == self.first_run_mode else None
            )
            self.wait_event.clear()
            if self._cloud_web:
                self._cloud_web_login_log = CloudWebLoginLog(
                    self.maaend_log_path.parent
                )
            elif not android:
                try:
                    await asyncio.to_thread(
                        _confirm_pc_window, self.maaend_root_path, pc_target
                    )
                except Exception as error:
                    await self.handle_pre_maaend_error(
                        "游戏窗口核验失败", error, kill_game=True
                    )
                    continue
            point(self, "start_script")
            await self.maaend_process_manager.open_process(
                self.maaend_exe_path,
                "--autostart",
                "--instance",
                self.maaend_instance_name,
                "--quit-after-run",
                stdout=asyncio.subprocess.PIPE,
                owned=not self._cloud_web,
            )
            self._replay.started = True
            # 只有进程真的起来了才算一次 MXU 启动；否则 debug/ 里还是上一轮的残留。
            self._mxu_launch_count += 1
            if not self._cloud_web:
                await asyncio.sleep(3)  # 等待 MaaEnd 启动完成
                if Config.setting.Function.IfSilence:
                    if await self.maaend_process_manager.minimize_window():
                        logger.success("静默模式: 成功隐藏 MaaEnd 窗口")
                    else:
                        logger.warning("静默模式: 隐藏 MaaEnd 窗口失败")
                await asyncio.sleep(1)
            point(self, "run")
            await self._wait_maaend_stage(stage_log_offsets)

            # 先保存首阶段结果，更新失败或取消不能抹掉已经完成的任务。
            point(
                self,
                "run",
                state="succeeded"
                if self.cur_user_log.status == "Success!"
                else "failed",
                key=self.stage,
            )
            if self.cur_user_log.status == "Success!":
                self.completed_phases[self.stage] = True
            else:
                # 更新接管和失败清理都可能结束游戏，先保留这次尝试的现场。
                await self._take_failure_shot()
            if update_log_offsets is not None and not self._cloud_web_login_required:
                await self._update_after_first_stage(
                    update_log_offsets, stage_label=stage_label
                )

            if self.cur_user_log.status == "Success!":
                await self.script_info.set_log(
                    f"检测到 MaaEnd 完成{stage_label}任务\n正在等待相关程序结束"
                )

                # 中止相关程序
                await self.kill_managed_process(kill_game=False)
                if (
                    self._cloud_web
                    and self.script_config.Run.TaskTransitionMethod == "ExitGame"
                    and any(
                        not self.completed_phases[mode]
                        for mode in mode_order[mode_index + 1 :]
                    )
                ):
                    if not await self._close_cloud_shell():
                        raise RuntimeError("云终末地网页外壳未退出，无法启动下一阶段")
                mode_index += 1
                i = 0
                self.task_dict = None

            else:
                logger.warning(
                    f"账号: {self.cur_user_uid} - 代理任务异常: {self.cur_user_log.status}"
                )
                await self.script_info.set_log(
                    f"{self.cur_user_log.status}\n正在中止相关程序"
                )

                # 中止相关程序
                async with self._replay_before_stop(
                    final=self._cloud_web_login_required
                    or (
                        (i >= run_times_limit or not self.retryable)
                        and (
                            self.stage == "Delivery"
                            or all(
                                self.completed_phases[name]
                                for name in mode_order[mode_index + 1 :]
                            )
                        )
                    )
                ):
                    await self.kill_managed_process(kill_game=not self._cloud_web)

                # MXU 已退出，这次尝试的现场要赶在更新接管或下一次重试启动 MXU
                # 之前取证，因为 MXU 一启动就会清空 debug/。
                await self._archive_failure_logs(
                    label=f"{stage_label}阶段第 {i} 次尝试"
                )

                try:
                    await Notify.send_notice(
                        LocalNotice(
                            title="账号自动代理出现异常！",
                            message=f"账号 {self.cur_user_item.name} 的自动代理出现一次异常",
                            ticker=f"{self.cur_user_item.name}的自动代理出现异常",
                            duration_seconds=3,
                        )
                    )
                except Exception:
                    pass

                if self._cloud_web_login_required:
                    break
                if not self.retryable:
                    logger.info("检测到不可恢复的错误，跳过后续重试")
                    i = run_times_limit

    def _has_runnable_task(self, *, cloud_adb: bool) -> bool:
        """云终末地的启动游戏任务由托管补充，不算业务任务。"""
        return any(
            any(tasks.values())
            for name, tasks in (self.task_dict or {}).items()
            if self.task_name_map.get(name) != _MAAEND_ANDROID_OPEN_GAME_TASK
        )

    async def handle_pre_maaend_error(
        self, error_message: str, e: Exception | None = None, *, kill_game: bool = True
    ):

        if e is None:
            logger.warning(f"账号: {self.cur_user_uid} - {error_message}")
            await Publisher.send(
                id=self.task_info.task_id,
                type="task.notice",
                data=WSTaskNoticeData(
                    sourceScriptType="MaaEnd",
                    level="error",
                    message=error_message,
                ),
            )
        else:
            logger.opt(exception=True).warning(
                f"账号: {self.cur_user_uid} - {error_message}: {e}"
            )
            await Publisher.send(
                id=self.task_info.task_id,
                type="task.notice",
                data=WSTaskNoticeData(
                    sourceScriptType="MaaEnd",
                    level="error",
                    message=f"{error_message}: {e}",
                ),
            )
        await self.cur_user_log.set_state(content=[f"{error_message}, 无日志记录"])
        await self.cur_user_log.set_state(status=error_message)

        await self._take_failure_shot()
        await self.kill_managed_process(kill_game=kill_game and not self._cloud_web)

        try:
            await Notify.send_notice(
                LocalNotice(
                    title="账号自动代理出现异常！",
                    message=f"账号 {self.cur_user_item.name} 自动代理时{error_message}",
                    ticker=f"{self.cur_user_item.name}的自动代理出现异常",
                    duration_seconds=3,
                )
            )
        except Exception:
            pass

    async def kill_managed_process(self, kill_game: bool = True) -> None:
        """中止关联进程

        Args:
            kill_game (bool): 是否同时关闭游戏或模拟器；等待登录画面超时后
                重试时传 False，保留游戏进度。
        """

        try:
            logger.info(f"中止 MaaEnd 进程: {self.maaend_exe_path}")
            point(self, "stop_script")
            await self.maaend_process_manager.kill()
            if not self._cloud_web:
                await process.kill_process(self.maaend_exe_path)
        except Exception as e:
            logger.opt(exception=True).warning(f"中止 MaaEnd 进程失败: {e}")
        if not kill_game:
            logger.info("保留游戏进程及当前启动进度")
            # 保留承载游戏的启动器，避免清理进程树时连带结束游戏。
            return
        await self.kill_game_process()

    async def kill_game_process(self) -> None:
        if self._cloud_web:
            await self._close_cloud_shell()
        elif self.device and self.device_close_pending:
            await self.device.close()
            self.device_close_pending = False

    def _maaend_task_option_supported(self, task_name: str, option_name: str) -> bool:
        """读取当前安装的 MaaEnd 是否声明了指定配置项。"""

        root_path = self._maaend_root_path()
        if root_path is None:
            return False
        try:
            return maaend_task_option_supported(root_path, task_name, option_name)
        except (OSError, KeyError, TypeError, ValueError) as error:
            logger.debug(f"读取 MaaEnd 选项声明失败 {task_name}.{option_name}: {error}")
            return False

    def _maaend_task_supported(self, task_name: str) -> bool | None:
        """读取当前安装的 MaaEnd 是否声明了指定任务。

        资源不可读时返回 None（未知），调用方据此不做移除判断。
        """

        root_path = self._maaend_root_path()
        if root_path is None:
            return None
        try:
            if self._cloud_web:
                return task_name in self._cloud_web_tasks()
            return maaend_task_supported(root_path, task_name)
        except (OSError, KeyError, TypeError, ValueError) as error:
            logger.debug(f"读取 MaaEnd 任务声明失败 {task_name}: {error}")
            return None

    def _maaend_root_path(self) -> Path | None:
        """获取 MaaEnd 安装目录；未完成 prepare 时回退到脚本配置。"""

        root_path = getattr(self, "maaend_root_path", None)
        if root_path is not None:
            return root_path
        script_config = getattr(self, "script_config", None)
        if script_config is None:
            return None
        path = str(script_config.Info.Path or "").strip()
        return Path(path) if path else None

    def _drop_removed_medication_task(self, tasks: list[dict[str, object]]) -> None:
        """新版 MaaEnd 将应急理智加强剂并入理智任务，移除旧独立任务。"""

        if self._maaend_task_supported("AutoUseSpMedication") is not False:
            return
        kept_tasks = [
            task
            for task in tasks
            if str(task.get("taskName", "")) != "AutoUseSpMedication"
        ]
        if len(kept_tasks) == len(tasks):
            return
        tasks[:] = kept_tasks
        logger.info("MaaEnd 当前版本已移除应急理智加强剂独立任务，改用理智任务内置选项")

    def _ensure_sanity_task(
        self, tasks: list[dict[str, object]], task_name: str
    ) -> dict[str, object] | None:
        """为新版拆分资源补齐旧配置实例中缺失的理智任务。"""

        for task in tasks:
            if str(task.get("taskName", "")) == task_name:
                return task

        task = {
            "id": f"automas-{task_name.lower()}",
            "taskName": task_name,
            "enabled": False,
            "enabledByController": {str(self.script_config.Game.ControllerType): True},
            "expanded": False,
            "optionValues": {},
        }
        tasks.append(task)
        logger.info(f"MaaEnd 配置实例缺少 {task_name}，已在运行副本中补齐任务")
        return task

    def _write_auto_essence_options(
        self,
        task: dict[str, object],
        sanity_task_key: dict[str, object],
    ) -> None:
        """按 MaaEnd 旧版/2.28+ 字段写入基质刷取任务。"""

        option_values = task.setdefault("optionValues", {})
        if not isinstance(option_values, dict):
            option_values = {}
            task["optionValues"] = option_values

        location = sanity_task_key.get("AutoEssenceSpecifiedLocation")
        location = location if isinstance(location, str) else ""
        target_weapons = _load_json_list(
            sanity_task_key.get("AutoEssenceTargetWeapons")
        )
        menu = sanity_task_key.get("AutoEssenceMenu")
        if menu not in {"Random", "Location", "Target"}:
            menu = "Target" if target_weapons else "Location"
        root_path = self._maaend_root_path()

        has_menu = self._maaend_task_option_supported("AutoEssence", "AutoEssenceMenu")
        if has_menu:
            option_values["AutoEssenceMenu"] = {
                "type": "select",
                "caseName": menu,
            }
            option_values.pop("AutoEssenceChooseLocation", None)
            option_values.pop("AutoEssenceSelectLocation", None)
        else:
            # 旧版只有 ChooseLocation checkbox；Target/Location 均退化为指定地点。
            option_values.pop("AutoEssenceMenu", None)

        def clear_target_options() -> None:
            """清除上一轮写入的目标武器选项，组名由 MaaEnd 资源决定。"""

            for key in [
                name
                for name in option_values
                if name.startswith(("AutoEssenceWeapons", "AutoEssenceWeaponType"))
            ]:
                option_values.pop(key, None)

        if menu != "Target" or not has_menu:
            clear_target_options()
            option_values.pop("AutoEssenceObtainModeClaimOnlyForcedFilter", None)

        if menu == "Target" and has_menu:
            # 未限制目标时保留 MaaEnd 资源声明的默认值（各武器类型全选），
            # 清除上一次目标模式留下的覆盖项即可表达“不限武器”。
            clear_target_options()
            try:
                target_groups = (
                    get_loaded_maaend_options(root_path).get(
                        "essenceTargetWeaponGroups", []
                    )
                    if root_path is not None
                    else []
                )
            except (OSError, KeyError, TypeError, ValueError) as error:
                logger.debug(f"读取 MaaEnd 目标武器分组失败: {error}")
                target_groups = []

            selected = set(target_weapons)
            matched_targets: set[str] = set()
            for group in target_groups:
                if not isinstance(group, dict):
                    continue
                group_value = group.get("value")
                options = group.get("options")
                if not isinstance(group_value, str) or not isinstance(options, list):
                    continue
                option_name = f"AutoEssenceWeapons{group_value}"
                switch_name = f"AutoEssenceWeaponType{group_value}"
                group_values = {
                    str(option.get("value"))
                    for option in options
                    if isinstance(option, dict) and option.get("value") is not None
                }
                selected_group_values = [
                    str(option.get("value"))
                    for option in options
                    if isinstance(option, dict) and option.get("value") in selected
                ]
                if not selected:
                    continue
                if selected_group_values:
                    matched_targets.update(selected_group_values)
                if self._maaend_task_option_supported("AutoEssence", option_name):
                    option_values[option_name] = {
                        "type": "checkbox",
                        "caseNames": selected_group_values,
                    }
                if self._maaend_task_option_supported("AutoEssence", switch_name):
                    option_values[switch_name] = {
                        "type": "switch",
                        "value": bool(selected.intersection(group_values)),
                    }

            unknown_targets = selected - matched_targets
            if unknown_targets:
                logger.warning(
                    "MaaEnd 目标武器配置包含当前资源不存在的选项，已忽略: "
                    + ", ".join(sorted(unknown_targets))
                )

            if self._maaend_task_option_supported(
                "AutoEssence", "AutoEssenceObtainModeClaimOnlyForcedFilter"
            ):
                option_values["AutoEssenceObtainModeClaimOnlyForcedFilter"] = {
                    "type": "select",
                    "caseName": "ObtainScaling2",
                }
        elif has_menu and menu == "Location":
            if location and self._maaend_task_option_supported(
                "AutoEssence", "AutoEssenceSelectLocation"
            ):
                option_values["AutoEssenceSelectLocation"] = {
                    "type": "select",
                    "caseName": location,
                }
        elif self._maaend_task_option_supported(
            "AutoEssence", "AutoEssenceChooseLocation"
        ):
            if location:
                option_values["AutoEssenceChooseLocation"] = {
                    "type": "checkbox",
                    "caseNames": [location],
                }
            else:
                # 空地点表示沿用 MaaEnd 默认地点集合，不写入空 checkbox。
                option_values.pop("AutoEssenceChooseLocation", None)

        if self._maaend_task_option_supported("AutoEssence", "AutoUseSpMedication"):
            option_values["AutoUseSpMedication"] = {
                "type": "select",
                "caseName": "UseMedication"
                if self.effective_task.IfAutoUseSpMedication
                else "EndTask",
            }

        # 旧版曾把该字段写入任务选项；清掉后避免新版把它当成未知选项。
        option_values.pop("AutoEssenceSpecifiedLocation", None)

    async def set_maaend(self, device_info: DeviceInfo | None) -> None:
        """写入 MaaEnd 运行前配置"""

        logger.info("开始配置 MaaEnd 运行参数: 自动代理")

        # 配置前关闭可能未正常退出的脚本进程
        await self.maaend_process_manager.kill()
        if self._cloud_web:
            if not await process.kill_process(self.maaend_exe_path, kill_tree=False):
                raise RuntimeError(
                    "无法退出当前安装的 MaaEnd，请关闭 MaaEnd 界面后重试"
                )
        else:
            await process.kill_process(self.maaend_exe_path)

        maaend_local_config = None
        if (self.maaend_set_path / "mxu-MaaEnd.json").exists():
            maaend_local_config = _utils_io.read_file(
                self.maaend_set_path / "mxu-MaaEnd.json"
            )

        config_base = maaend_config_base(self.cur_user_config.info.mode)
        maaend_config_path = (
            Path.cwd() / f"data/{self.script_info.script_id}/Temp"
            if config_base == CONFIG_BASE_NATIVE
            else maaend_mas_config_dir(
                self.script_info.script_id,
                str(self.cur_user_uid),
                config_base,
            )
        )
        maaend_config_file = maaend_config_path / "mxu-MaaEnd.json"
        if not maaend_config_file.exists():
            raise FileNotFoundError(
                "未找到 MaaEnd 配置文件, 请先完成「MaaEnd 配置」步骤"
            )

        # 下发前归档 MAS 配置到账号池（下发源；带覆写常规配置覆盖层字段侧车，
        # 指纹去重，失败不阻断运行）。原生来源无 MAS 配置目录，不归档；native
        # 池由 manager.prepare 在任务级一次性归档
        if config_base != CONFIG_BASE_NATIVE:
            archive_mas_runtime_backup(
                self.script_info.script_id,
                str(self.cur_user_uid),
                maaend_config_path,
                overlay=read_overlay_values(self.cur_user_config),
                # 备份标注来源：tri_state 池跨来源恢复靠它切回
                base=config_base,
            )

        _utils_io.swap_in_dir(maaend_config_path, self.maaend_set_path)
        _utils_io.mark_native_config_injected(
            Path.cwd() / f"data/{self.script_info.script_id}/Temp",
            self.maaend_set_path,
            script_id=self.script_info.script_id,
        )
        maaend_set = _utils_io.read_file(self.maaend_set_path / "mxu-MaaEnd.json")
        for field in ("version", "interfaceTaskSnapshot"):
            maaend_set.pop(field, None)
            if maaend_local_config is not None and field in maaend_local_config:
                maaend_set[field] = maaend_local_config[field]

        settings = maaend_set.get("settings")
        if isinstance(settings, dict):
            settings.pop("welcomeShownHash", None)

        if maaend_local_config is not None:
            local_settings = maaend_local_config.get("settings")
            if (
                isinstance(local_settings, dict)
                and "welcomeShownHash" in local_settings
            ):
                maaend_set.setdefault("settings", {})["welcomeShownHash"] = (
                    local_settings["welcomeShownHash"]
                )

        instances = maaend_set.get("instances")
        if not isinstance(instances, list) or len(instances) == 0:
            raise ValueError(
                "MaaEnd 配置文件中未找到可运行实例，请先完成「MaaEnd 配置」步骤"
            )

        maaend_instance = None
        for instance in instances:
            if instance.get("id") == "automas" or instance.get("name") == "AUTO-MAS":
                maaend_instance = instance
                break
            if instance.get("id") == maaend_set.get("lastActiveInstanceId"):
                maaend_instance = instance
                break
        if maaend_instance is None:
            maaend_instance = instances[0]
        self.maaend_instance_name = (
            maaend_instance.get("name")
            or maaend_instance.get("customName")
            or "AUTO-MAS"
        )
        controller_type = str(self.script_config.Game.ControllerType)
        maaend_instance["controllerName"] = controller_type
        if controller_type in ("ADB", "CloudADB") and self.device is None:
            saved = maaend_instance.get("savedDevice") or {}
            name = saved.get("adbDeviceName")
            if not name:
                raise ValueError(
                    "请选择模拟器或在 MaaEnd 配置中指定可连接的原生 ADB 设备"
                )
            from maa.toolkit import Toolkit

            available = await asyncio.to_thread(Toolkit.find_adb_devices)
            if sum(dev.name == name for dev in available) != 1:
                raise ValueError("原生 ADB 设备未连接或名称不唯一，请重新选择模拟器")
        if device_info is not None:
            from auto_mas_core.host import core

            maaend_instance["savedDevice"] = {
                "adbDeviceName": (await core.MaaFWManager.convert_adb(device_info)).name
            }
        maaend_tasks = maaend_instance.get("tasks")
        if not isinstance(maaend_tasks, list):
            raise ValueError("MaaEnd 配置实例中未找到任务列表")
        cloud_web_tasks = None
        if self._cloud_web:
            cloud_web_tasks = self._cloud_web_tasks(
                resource_name=maaend_instance.get("resourceName") or None
            )
            maaend_instance["controllerName"] = CLOUD_WEB_CONTROLLER
            maaend_instance.pop("savedDevice", None)
            maaend_instance["id"] = "automas"
            maaend_instance["name"] = self.maaend_instance_name
            maaend_set["instances"] = [maaend_instance]
            maaend_set["lastActiveInstanceId"] = "automas"
            # 首次加载的预设会覆盖活动实例，运行副本只能使用已绑定的实例。
            maaend_set["presetInitialized"] = True
            # 只改本轮运行副本，来源配置中的本地任务与设备选择仍由配置快照保存。
            maaend_tasks[:] = [
                task
                for task in maaend_tasks
                if task.get("taskName") in cloud_web_tasks
                or task.get("taskName") == "__MXU_KILLPROC__"
            ]

        if_quick_config = self.cur_user_config.info.if_quick_config
        if if_quick_config:
            self._drop_removed_medication_task(maaend_tasks)

        account_id = str(self.cur_user_config.info.id).strip()
        if not self._cloud_web and (if_quick_config or account_id):
            replace_account_switch_task(
                root=self.maaend_root_path,
                tasks=maaend_tasks,
                account_id=account_id,
                controller_type=str(self.script_config.Game.ControllerType),
                task_id=f"mas{self.cur_user_uid.hex[:4]}",
            )

        cloud_launch_task = None
        if controller_type in ("ADB", "CloudADB"):
            if self._maaend_task_supported(_MAAEND_ANDROID_OPEN_GAME_TASK) is not True:
                raise ValueError("当前 MaaEnd 不支持安卓启动游戏任务，请更新 MaaEnd")
            # 游戏启动由上游任务完成，其选项决定客户端；先于账号切换执行。
            cloud_launch_task = _place_managed_task(
                maaend_tasks,
                task_name=_MAAEND_ANDROID_OPEN_GAME_TASK,
                task_id="automas-android-open-game",
                controller_type=controller_type,
                enabled=True,
                first=True,
            )

        if controller_type == "Win32-Front":
            actions = maaend_instance.get("preActions")
            if isinstance(actions, list):
                actions[:] = [
                    item
                    for item in actions
                    if item.get("id") != _AUTOMAS_GAME_PRE_ACTION_ID
                ]
            for task in maaend_tasks:
                if (
                    task.get("taskName") == _MAAEND_CLOSE_GAME_TASK
                    and task.get("enabled")
                    and self.device
                ):
                    raise ValueError("绑定鹰角启动器时请停用原生 CloseGamePC 任务")
                if task.get("taskName") == _MAAEND_LAUNCH_GAME_PRETASK:
                    self.launcher_game_setting_options = dict(
                        task.get("optionValues") or {}
                    )
                    task["enabled"] = False
            if not self.device:
                options = self.launcher_game_setting_options
                hdr = self.script_config.Game.AutoHDR
                apply = self.script_config.Game.SetResolution or hdr != "Unchanged"
                options["LaunchGamePCGameSetting"] = {"type": "switch", "value": apply}
                if hdr != "Unchanged":
                    options["LaunchGamePCAutoHDR"] = {"type": "select", "value": hdr}

        # 加载 i18n 配置
        settings = maaend_set["settings"]
        if settings["language"] == "system":
            settings["language"] = "zh-CN"
        maaend_i18n = await asyncio.to_thread(
            load_maaend_task_i18n,
            self.maaend_root_path,
            str(settings["language"]),
        )
        maaend_interface_i18n = await asyncio.to_thread(
            load_maaend_interface_i18n,
            self.maaend_root_path,
            str(settings["language"]),
        )
        self.reward_item_labels.update(
            (key.removeprefix("iconRecognition.name."), label)
            for key, label in maaend_interface_i18n.items()
            if key.startswith("iconRecognition.name.")
        )
        self.inventory_status_messages.update(
            re.sub(r"<[^>]*>", "", message).strip()
            for key, message in maaend_interface_i18n.items()
            if key.startswith("task.ProtocolSpace.focus.supply_plan.")
        )
        self.account_switch_task_name = maaend_i18n["AccountSwitch"]
        self.color_match_failed_message = maaend_interface_i18n[
            "task.SceneManager.focus.color_match_failed_prefix"
        ]
        if self._cloud_web:
            self._cloud_web_login_text = maaend_plain_text(
                maaend_interface_i18n.get(
                    "task.SceneManager.focus.cloud_web_login_required", ""
                )
            )

        removed_task_names = (
            _disable_removed_tasks(maaend_tasks, maaend_i18n)
            if if_quick_config
            else set()
        )

        def get_task_book_name(task: dict[str, object]) -> str:
            if not if_quick_config:
                return str(
                    task.get("customName")
                    or maaend_i18n.get(str(task["taskName"]), str(task["taskName"]))
                )
            return maaend_i18n.get(str(task["taskName"]), str(task["taskName"]))

        sanity_task_key = {}
        sanity_task_type = ""
        native_sanity = self.effective_sanity_strategy == "Native"
        inventory_sanity = self.effective_sanity_strategy == "Inventory"
        essence_key = None
        if if_quick_config:
            if (
                self._quick_sanity_task_enabled("ProtocolSpace")
                and not native_sanity
                and (cloud_web_tasks is None or "ProtocolSpace" in cloud_web_tasks)
            ):
                if not inventory_sanity:
                    sanity_task_key, _ = (
                        self.cur_user_config.get_effective_sanity_task_key(
                            self._plan_run_at
                        )
                    )
                    sanity_task_type = sanity_task_key["SanityTaskType"]
                self._ensure_sanity_task(maaend_tasks, "ProtocolSpace")
            if self._quick_sanity_task_enabled("AutoEssence") and (
                cloud_web_tasks is None or "AutoEssence" in cloud_web_tasks
            ):
                essence_key = self.cur_user_config.get_effective_essence_task_key(
                    self._plan_run_at
                )
                if essence_key is not None:
                    self._ensure_sanity_task(maaend_tasks, "AutoEssence")
            # 两个原生任务在同一队列中运行，库存保持先于基质刷取。
            indices = [
                i
                for i, task in enumerate(maaend_tasks)
                if task.get("taskName") in _MAAEND_SANITY_TASK_NAMES
            ]
            ordered = sorted(
                (maaend_tasks[i] for i in indices),
                key=lambda task: task["taskName"] == "AutoEssence",
            )
            for index, task in zip(indices, ordered, strict=True):
                maaend_tasks[index] = task

        if self.task_dict is None:
            # 首次运行时按 MAS 配置生成本轮任务表，后续重试只收束这张表
            self.task_dict = {}
            self.task_name_map = {}
            sanity_configured: set[str] = set()

            for task in maaend_tasks:
                task_name_value = str(task.get("taskName"))
                if task_name_value.startswith("__MXU_") or task_name_value == (
                    _MAAEND_CLOSE_GAME_TASK
                ):
                    continue

                if task_name_value in removed_task_names:
                    continue

                task_enabled = bool(task.get("enabled", False))
                if if_quick_config:
                    if task_name_value in _MAAEND_SANITY_TASK_NAMES:
                        native = (
                            native_sanity
                            if task_name_value == "ProtocolSpace"
                            else self.cur_user_config.info.auto_essence_mode == "Native"
                        )
                        task_enabled = self._quick_sanity_task_enabled(
                            task_name_value
                        ) and (
                            task_enabled
                            if native
                            else task_name_value not in sanity_configured
                        )
                        if task_enabled:
                            sanity_configured.add(task_name_value)
                    elif task_name_value == MAAEND_DELIVERY_TASK:
                        task_enabled = getattr(
                            self.effective_task, f"If{MAAEND_DELIVERY_TASK}"
                        )
                    elif task_name_value == MAAEND_AUTO_COLLECT_TASK:
                        task_enabled = bool(
                            self.effective_task.IfAutoCollect
                            and any(self.auto_collect_routes.values())
                        )
                    elif task_name_value in MAAEND_TASKS:
                        task_enabled = getattr(
                            self.effective_task, f"If{task_name_value}"
                        )

                if if_quick_config:
                    task_enabled = _task_enabled_for_mode(
                        task_name_value, task_enabled, self.stage
                    )
                if (
                    task_name_value == _MAAEND_ACCOUNT_SWITCH_TASK
                    and self.stage != self.first_run_mode
                ):
                    task_enabled = False

                if if_quick_config and self._daily_once_task_done(task_name_value):
                    task_enabled = False

                task_name = get_task_book_name(task)
                self.task_name_map[task_name] = task_name_value
                if task_name not in self.task_dict:
                    self.task_dict[task_name] = {}
                self.task_dict[task_name][task["id"]] = task_enabled

            if if_quick_config:
                for name in _MAAEND_SANITY_TASK_NAMES:
                    native = (
                        native_sanity
                        if name == "ProtocolSpace"
                        else self.cur_user_config.info.auto_essence_mode == "Native"
                    )
                    if (
                        native
                        and self._quick_sanity_task_enabled(name)
                        and not any(
                            task.get("taskName") == name and task.get("enabled", False)
                            for task in maaend_tasks
                        )
                    ):
                        label = "协议空间" if name == "ProtocolSpace" else "基质刷取"
                        message = f"账号 {self.cur_user_item.name} 未在 MaaEnd 配置中启用{label}，已跳过该任务"
                        logger.warning(message)
                        await Publisher.send(
                            id=self.task_info.task_id,
                            type="task.notice",
                            data=WSTaskNoticeData(
                                sourceScriptType="MaaEnd",
                                level="warning",
                                message=message,
                            ),
                        )

            if removed_task_names:
                warning_message = (
                    f"账号 {self.cur_user_item.name} 的 MaaEnd 配置中存在"
                    f"当前版本已移除的任务：{'、'.join(sorted(removed_task_names))}，"
                    "已自动跳过，请重做「MaaEnd 配置」以同步最新任务列表"
                )
                logger.warning(warning_message)
                await Publisher.send(
                    id=self.task_info.task_id,
                    type="task.notice",
                    data=WSTaskNoticeData(
                        sourceScriptType="MaaEnd",
                        level="warning",
                        message=warning_message,
                    ),
                )

        # 按本轮任务表写回 MaaEnd 运行配置
        for task in maaend_tasks:
            task_name_value = str(task.get("taskName"))
            # 进程由 MAS 统一收尾，禁用 MXU 的结束进程任务。
            if task_name_value == "__MXU_KILLPROC__":
                task["enabled"] = False
            if task_name_value.startswith("__MXU_"):
                continue

            task_name = get_task_book_name(task)
            if str(task.get("taskName")) in removed_task_names:
                task["enabled"] = False
                if task_name in self.task_dict:
                    self.task_dict[task_name].pop(task["id"], None)
                continue

            if task_name_value != _MAAEND_CLOSE_GAME_TASK:
                task["enabled"] = self.task_dict.get(task_name, {}).get(
                    task["id"], False
                )

            if cloud_launch_task is task:
                # 模拟器可能在失败重试后重启，每轮都交由上游重新启动游戏。
                task["enabled"] = True
                self.task_dict.setdefault(task_name, {})[task["id"]] = True
                self.task_name_map[task_name] = task_name_value

            if not task.get("enabled", False):
                continue

            if if_quick_config and task_name_value == MAAEND_DELIVERY_TASK:
                task.setdefault("optionValues", {})
                task["optionValues"]["SeizeDeliveryJobsReward"] = {
                    "type": "input",
                    "values": {
                        "Reward": str(self.effective_task.SeizeDeliveryJobsReward)
                    },
                }
                task["optionValues"]["SeizeDeliveryJobsCommissionSource"] = {
                    "type": "select",
                    "caseName": self.effective_task.SeizeDeliveryJobsCommissionSource,
                }
            elif if_quick_config and task_name_value == MAAEND_AUTO_COLLECT_TASK:
                MaaEndResourceLoader.get_loaded(
                    self.maaend_root_path
                ).write_auto_collect_options(task, self.auto_collect_routes)
            elif (
                if_quick_config
                and inventory_sanity
                and task_name_value == "ProtocolSpace"
            ):
                MaaEndResourceLoader.get_loaded(
                    self.maaend_root_path
                ).write_inventory_options(
                    task=task,
                    limits=self.effective_task.SupplyPlanLimits,
                    claim_mode=self.effective_task.ProtocolSpaceObtainModeClaim,
                    use_medication=self.effective_task.IfAutoUseSpMedication,
                )
            elif (
                if_quick_config
                and not native_sanity
                and task_name_value == "ProtocolSpace"
            ):
                task.setdefault("optionValues", {})
                # 指定关卡属于 ByCount 分支，避免原生库存目标模式屏蔽计划表关卡。
                if self._maaend_task_option_supported(
                    "ProtocolSpace", "ProtocolSpaceMode"
                ):
                    task["optionValues"]["ProtocolSpaceMode"] = {
                        "type": "select",
                        "caseName": "ByCount",
                    }
                # MaaEnd 2.28 重命名了领取方式字段；新资源存在时切换到新字段，
                # 旧资源则保留源配置中的旧字段。
                supports_obtain_mode = self._maaend_task_option_supported(
                    "ProtocolSpace", "ProtocolSpaceObtainMode"
                )
                supports_obtain_mode_claim = self._maaend_task_option_supported(
                    "ProtocolSpace", "ProtocolSpaceObtainModeClaim"
                )
                if supports_obtain_mode:
                    task["optionValues"].pop("ProtocolSpaceSuccessAction", None)
                if supports_obtain_mode_claim:
                    task["optionValues"].pop("ProtocolSpaceUsePermit", None)
                if supports_obtain_mode:
                    task["optionValues"]["ProtocolSpaceObtainMode"] = {
                        "type": "select",
                        "caseName": "ObtainScaling2",
                    }
                if supports_obtain_mode_claim:
                    task["optionValues"]["ProtocolSpaceObtainModeClaim"] = {
                        "type": "select",
                        "caseName": "ObtainScaling2",
                    }
                task["optionValues"]["ProtocolSpaceTab"] = {
                    "type": "select",
                    "caseName": sanity_task_type,
                }
                if sanity_task_type == "CrisisDrills":
                    MaaEndResourceLoader.get_loaded(
                        self.maaend_root_path
                    ).validate_crisis_drills(sanity_task_key["CrisisDrills"])
                for option in (
                    "OperatorProgression",
                    "WeaponProgression",
                    "CrisisDrills",
                ):
                    task["optionValues"][option] = {
                        "type": "select",
                        "caseName": sanity_task_key[option],
                    }
                if self._maaend_task_option_supported(
                    "ProtocolSpace", "ProtocolSpaceUseSpMedication"
                ):
                    task["optionValues"]["ProtocolSpaceUseSpMedication"] = {
                        "type": "select",
                        "caseName": "UseMedication"
                        if self.effective_task.IfAutoUseSpMedication
                        else "EndTask",
                    }
                reward_option = sanity_task_key.get("RewardsSetOption")
                if reward_option == "RewardsSetA":
                    if sanity_task_type == "OperatorProgression":
                        if sanity_task_key["OperatorProgression"] == "OperatorEXP":
                            task["optionValues"]["OperatorEXPRewardsSetOption"] = {
                                "type": "select",
                                "caseName": "CognitiveCarriers",
                            }
                        elif sanity_task_key["OperatorProgression"] == "Promotions":
                            task["optionValues"]["PromotionsRewardsSetOption"] = {
                                "type": "select",
                                "caseName": "Protoset",
                            }
                        elif sanity_task_key["OperatorProgression"] == "SkillUp":
                            task["optionValues"]["SkillUpRewardsSetOption"] = {
                                "type": "select",
                                "caseName": "Protohedron",
                            }
                    elif (
                        sanity_task_type == "WeaponProgression"
                        and sanity_task_key["WeaponProgression"] == "WeaponTune"
                    ):
                        task["optionValues"]["WeaponTuneRewardsSetOption"] = {
                            "type": "select",
                            "caseName": "HeavyCastDie",
                        }
                elif reward_option == "RewardsSetB":
                    if sanity_task_type == "OperatorProgression":
                        if sanity_task_key["OperatorProgression"] == "OperatorEXP":
                            task["optionValues"]["OperatorEXPRewardsSetOption"] = {
                                "type": "select",
                                "caseName": "AdvancedCombatRecord",
                            }
                        elif sanity_task_key["OperatorProgression"] == "Promotions":
                            task["optionValues"]["PromotionsRewardsSetOption"] = {
                                "type": "select",
                                "caseName": "Protodisk",
                            }
                        elif sanity_task_key["OperatorProgression"] == "SkillUp":
                            task["optionValues"]["SkillUpRewardsSetOption"] = {
                                "type": "select",
                                "caseName": "Protoprism",
                            }
                    elif (
                        sanity_task_type == "WeaponProgression"
                        and sanity_task_key["WeaponProgression"] == "WeaponTune"
                    ):
                        task["optionValues"]["WeaponTuneRewardsSetOption"] = {
                            "type": "select",
                            "caseName": "CastDie",
                        }
            elif if_quick_config and task_name_value == "AutoEssence":
                if essence_key is not None:
                    self._write_auto_essence_options(task, essence_key)

        # 只跟踪本轮实际启用的任务，避免禁用条目占用同名任务的结果位置。
        enabled_ids = {
            task["id"] for task in maaend_tasks if task.get("enabled", False)
        }
        self.task_dict = {
            name: {task_id: True for task_id in tasks if task_id in enabled_ids}
            for name, tasks in self.task_dict.items()
            if any(task_id in enabled_ids for task_id in tasks)
        }

        # 原生 CDK（含 MXU 加密值）优先；全局 CDK 仅作运行期补充，
        # 随 manager 的原生配置快照恢复，不写回脚本或账号配置来源。
        global_cdk = str(Config.setting.Update.MirrorChyanCDK or "").strip()
        if global_cdk:
            mirror_settings = settings.get("mirrorChyan")
            if mirror_settings is None:
                mirror_settings = {}
                settings["mirrorChyan"] = mirror_settings
            if not isinstance(mirror_settings, dict):
                raise ValueError("MaaEnd 镜像更新配置不是有效对象")
            if not any(
                str(mirror_settings.get(key) or "").strip()
                for key in ("cdk", "cdkEncrypted")
            ):
                mirror_settings["cdk"] = global_cdk

        # 失败日志包的取证时机取决于 MXU 是否每次启动都清空 debug/：要保存日志包时
        # 强制打开「启动时清理日志」，一次尝试的现场就只有这一轮。打包失败过则反过来
        # 强制关闭，宁可下一轮日志混一点，也要保住还没保存成功的现场。同样随 manager
        # 的原生配置快照恢复，不写回脚本或账号配置来源。
        if self.script_config.Run.IfSaveLogBundle:
            settings["autoClearLogsOnLaunch"] = not self._bundle_failed

        if self._cloud_web and self.task_dict:
            await self._prepare_cloud_web_window(maaend_instance)

        _utils_io.write_file(self.maaend_set_path / "mxu-MaaEnd.json", maaend_set)
        _utils_io.mark_native_config_injected(
            Path.cwd() / f"data/{self.script_info.script_id}/Temp",
            self.maaend_set_path,
            script_id=self.script_info.script_id,
        )
        logger.success("MaaEnd 运行参数配置完成: 自动代理")

    async def check_log(
        self,
        log_content: list[str],
        latest_time: datetime,
        if_stream_end: bool = False,
    ) -> None:
        """日志回调"""

        log = "".join(log_content)
        await self.cur_user_log.set_state(content=log_content)
        if any(re.search(r"任务完成:\s*[^\r\n]+", line) for line in log_content):
            from auto_mas_core.host.core_script_update_queue import (
                report_script_task_completed,
            )

            report_script_task_completed()
        await self.script_info.set_log(log)
        if self._cloud_web and (
            self._cloud_web_login_required
            or self._cloud_web_login_text
            and self._cloud_web_login_text in maaend_plain_text(log)
        ):
            self._cloud_web_login_required = True
            self.retryable = False
            await self.cur_user_log.set_state(status=_CLOUD_WEB_LOGIN_MESSAGE)
        elif "资源加载失败" in log:
            # 资源文件损坏/缺失，重启脚本也不会好：不再重试
            await self.cur_user_log.set_state(status="MaaEnd 资源加载失败")
            self.retryable = False
        elif any(
            message in log
            # MXU 现行文案为「没有可执行的任务」，与旧文案并列；不用公共前缀，
            # 避免误命中「没有可执行路径点」「没有可执行的子任务」等运行期文案
            for message in (
                "没有可以启动的任务",
                "没有启用的任务",
                "没有可执行任务",
                "没有可执行的任务",
            )
        ):
            await self.cur_user_log.set_state(
                status="MaaEnd 没有可执行任务，请检查任务配置"
            )
            self.retryable = False
        elif "快捷键开始任务：失败" in log or "任务启动失败" in log:
            await self.cur_user_log.set_state(status="MaaEnd 任务启动失败")
        elif "resolution check failed" in log:
            await self.cur_user_log.set_state(
                status="游戏分辨率设置错误，请重设分辨率比例为16:9"
            )
            self.retryable = False
        elif self.color_match_failed_message and self.color_match_failed_message in log:
            await self.cur_user_log.set_state(
                status="MaaEnd 颜色识别失败，请关闭滤镜或 HDR"
            )
            self.retryable = False
        elif f"任务失败: {self.account_switch_task_name}" in log:
            await self.cur_user_log.set_state(status="MaaEnd 账号切换失败")
        elif if_stream_end:
            if self.task_dict is None:
                await self.cur_user_log.set_state(status="MaaEnd 未加载任何任务")
            else:
                try:
                    task_name = ""
                    completed_task_names: set[str] = set()
                    task_index = {
                        k: {"index": 0, "list": list(v.keys())}
                        for k, v in self.task_dict.items()
                    }
                    for log_line in self.cur_user_log.content:
                        match = re.search(r"任务开始:\s*(.+)", log_line)
                        task_name = match.group(1) if match else task_name
                        if (
                            task_name in self.task_dict
                            and f"任务完成: {task_name}" in log_line
                        ):
                            self.task_dict[task_name][
                                task_index[task_name]["list"][
                                    task_index[task_name]["index"]
                                ]
                            ] = False
                            completed_task_names.add(
                                self.task_name_map.get(task_name, task_name)
                            )
                            task_index[task_name]["index"] += 1
                        elif (
                            task_name in task_index
                            and f"任务失败: {task_name}" in log_line
                        ):
                            task_index[task_name]["index"] += 1

                    if self.cur_user_config.info.if_quick_config:
                        await self._mark_daily_once_tasks_completed(
                            completed_task_names
                        )

                    unfinished_tasks = {}
                    for task_name, task_status in self.task_dict.items():
                        task_ids = [
                            task_id
                            for task_id, enabled in task_status.items()
                            if enabled
                        ]
                        if task_ids:
                            unfinished_tasks[task_name] = task_ids

                    if unfinished_tasks:
                        logger.info(f"MaaEnd 未完成任务列表: {unfinished_tasks}")
                        await self.cur_user_log.set_state(
                            status=f"MaaEnd 部分任务执行失败: {'、'.join(unfinished_tasks)}"
                        )
                    else:
                        await self.cur_user_log.set_state(status="Success!")
                except Exception as e:
                    logger.opt(exception=True).warning(
                        f"MaaEnd 任务执行情况解析失败: {e}"
                    )
                    await self.cur_user_log.set_state(
                        status="MaaEnd 任务执行情况解析失败"
                    )

        elif self.is_log_stalled(
            latest_time, minutes=self.script_config.Run.RunTimeLimit
        ):
            await self.cur_user_log.set_state(status="MaaEnd 进程超时")
        else:
            await self.cur_user_log.set_state(status="MaaEnd 正常运行中")

        logger.debug(f"MaaEnd 日志分析结果: {self.cur_user_log.status}")
        if self.cur_user_log.status != "MaaEnd 正常运行中":
            logger.info(f"MaaEnd 任务结果: {self.cur_user_log.status}, 日志锁已释放")
            self.wait_event.set()

    def _record_error_screenshot(self, path: Path) -> None:
        """登记一张诊断截图：本次尝试清单用于去重，整轮清单供收尾报告取图。"""
        self._attempt_screenshot_paths.append(path)
        self.error_screenshot_paths.append(path)

    @staticmethod
    def find_failure_window(game_path: Path) -> int | None:
        """按终末地既有主窗口标识确认目标，不把同进程弹窗计为另一个游戏。"""
        import psutil
        import win32gui
        import win32process

        def find() -> int | None:
            expected_path = game_path.resolve()
            if not expected_path.is_file():
                return None
            candidates: list[tuple[int, psutil.Process]] = []

            def collect(hwnd: int, _: int) -> bool:
                try:
                    if (
                        not win32gui.IsWindowVisible(hwnd)
                        or win32gui.GetClassName(hwnd) != "UnityWndClass"
                        or win32gui.GetWindowText(hwnd) != "Endfield"
                    ):
                        return True
                    _, pid = win32process.GetWindowThreadProcessId(hwnd)
                    process = psutil.Process(pid)
                    if Path(process.exe()).resolve() != expected_path:
                        return True
                    left, top, right, bottom = win32gui.GetClientRect(hwnd)
                    if right > left and bottom > top:
                        candidates.append((hwnd, process))
                except (OSError, psutil.Error):
                    pass
                return True

            win32gui.EnumWindows(collect, 0)
            if len(candidates) != 1:
                return None
            hwnd, process = candidates[0]
            if (
                not process.is_running()
                or not win32gui.IsWindow(hwnd)
                or win32process.GetWindowThreadProcessId(hwnd)[1] != process.pid
                or Path(process.exe()).resolve() != expected_path
            ):
                return None
            return hwnd

        return find()

    async def _failure_window_handle(self) -> int | None:
        if self.script_config.Game.ControllerType != "Win32-Front":
            return None
        expected = self.device.control.config.info.path if self.device else None
        target = await asyncio.to_thread(_pc_client, expected)
        if target is None:
            return None
        return await asyncio.to_thread(self.find_failure_window, Path(target.exe))

    async def _capture_failure_shot(self) -> Path | None:
        if self._attempt_start_ns is None:
            return None
        existing = await asyncio.to_thread(
            _format_maaend.collect_recent_error_images,
            self.maaend_root_path,
            started_at_ns=self._attempt_start_ns,
            ended_at_ns=time_ns(),
            diagnostic_paths=tuple(self._attempt_screenshot_paths),
        )
        if existing:
            return None
        if self._cloud_web:
            # 网页壳失败截图由 MaaEnd 按 CloudWeb 的截图方式生成。
            return None

        if self.script_config.Game.ControllerType == "Win32-Front":
            hwnd = await self._failure_window_handle()
            if hwnd is None:
                return None
            image = await self.capture_win32(hwnd)
        else:
            if self.emulator_info is None:
                return None
            host_adb = await device_adb(self.device)
            if host_adb is not None:
                from PIL import Image

                data = await host_adb.screencap_png()
                with Image.open(io.BytesIO(data)) as source:
                    image = source.convert("RGB")
            else:
                adb_path = self.device.control.get_adb_path()
                if not adb_path:
                    return None
                image = await self.capture_adb(adb_path, self.emulator_info.adb_address)
        # 此后同步保存并回调，避免取消后后台保存线程交回迟到的图片。
        return self._failure_capture.save(image, dir_name="maaend-failure")

    async def _take_failure_shot(self) -> None:
        shot = await self._failure_capture.run(self._capture_failure_shot, once=True)
        if shot is not None:
            self._record_error_screenshot(shot)
            if (log := getattr(self, "cur_user_log", None)) is not None:
                self._failure_shots[log.uid] = shot

    async def _archive_failure_logs(self, *, label: str) -> bool:
        """在 MXU 退出后、下次启动清日志前归档；重复调用等待同一作业。

        返回 False 表示现场未完整保存，后续会话必须关闭启动清理。
        取消只能停止等待，后台线程由收尾继续等待，不能提前清掉现场。
        """

        if not self.script_config.Run.IfSaveLogBundle:
            return True
        target_dir = self.script_config.Run.LogBundlePath or Path.cwd() / "debug/maaend"
        root_path = self.maaend_root_path
        if root_path is None:
            return True
        if self._bundle_job is None:
            if self._archived_launch_count >= self._mxu_launch_count:
                return True
            self._bundle_job = asyncio.create_task(
                self._run_bundle_job(
                    Path(target_dir),
                    root_path,
                    label=label,
                    launches=self._mxu_launch_count,
                )
            )
        job = self._bundle_job
        try:
            return await asyncio.shield(job)
        except Exception:
            return False  # 作业内部已记过日志
        finally:
            if job.done():
                self._bundle_job = None

    async def _run_bundle_job(
        self,
        target_dir: Path,
        root_path: Path,
        *,
        label: str,
        launches: int,
    ) -> bool:
        """打包作业本体：一次现场一份日志包，规则同 MXU 的日志导出。

        Returns:
            bool: 现场是否已经安全落盘。
        """

        try:
            export = await asyncio.to_thread(export_failure_logs, target_dir, root_path)
        except Exception as error:
            self._bundle_failed = True
            logger.opt(exception=True).warning(f"保存 MaaEnd 失败日志包失败: {error}")
            return False
        if export is None:
            # 这份现场确实没有可打包的内容，反复重试没有意义，记下已归档。
            self._archived_launch_count = launches
            logger.warning(f"MaaEnd {label}失败日志包没有可打包的内容")
            return True
        if export.failed_files:
            # 部分文件读不到时拿到的只是残缺包，不能当成「现场已保存」：既不消费这次
            # 待归档现场（收尾还能再取一次，把当时读不到的文件补进去），也让本轮后续
            # 启动不再清日志，免得漏包文件在安装目录里的唯一一份被删掉。
            self._bundle_failed = True
            message = (
                f"MaaEnd {label}失败日志包不完整: {export.directory}"
                f"（{len(export.volumes)} 卷，{export.failed_files} 个文件未能写入，"
                "本轮后续启动不再清理日志）"
            )
            logger.warning(message)
            await push_dispatch_log(self.script_info, message)
            return False
        self._archived_launch_count = launches
        message = (
            f"MaaEnd {label}失败日志包已保存: {export.directory}"
            f"（{len(export.volumes)} 卷）"
        )
        logger.success(message)
        await push_dispatch_log(self.script_info, message)
        return True

    def _replay_before_stop(self, *, final: bool = True):
        return self._replay.before_stop(
            failed=final
            and self._replay.started
            and self.cur_user_log.status != "Success!"
            and (self.update_failed or not all(self.completed_phases.values()))
            and not self.stopped_manually
            and self.script_config.Run.failure_replay_enabled
        )

    async def finish(self):
        """收尾：取证、关游戏或模拟器、写历史与统计、推送结果并给出账号结论。

        资源归属：设备票由 L2 持有，本方法只按 MaaEnd 原有规则关闭本轮启动的
        游戏/模拟器，不释放设备票；配置由所属层在收尾后统一提交。
        """

        if self.check_result != "Pass" or not self.prepared:
            return

        # 更新会话里的节点进度行可能还在队列中，先落盘再判定日志结论。
        await self._drain_writes()

        completed = all(self.completed_phases.values()) and not self.update_failed
        await self.maaend_log_monitor.stop()
        if not completed:
            # 总时限或异常可能绕过主循环失败分支；必须赶在关游戏/模拟器之前。
            await self._take_failure_shot()
        if self._cloud_web:
            self.keeps_game_on_finish = self.game_start_attempted and (
                not self.script_config.Game.CloseOnFinish
                or self._cloud_web_login_required
            )
        else:
            self.keeps_game_on_finish = (
                self.game_start_attempted
                and completed
                and not self.script_config.Game.CloseOnFinish
                and self.expander.is_last_participating_user(self.cur_user_item)
            )
        # 没有尝试启动游戏或模拟器时，仅结束脚本，保留用户已有的会话。
        try:
            async with self._replay_before_stop():
                await self.kill_managed_process(
                    kill_game=self.game_start_attempted
                    and not self.keeps_game_on_finish
                )
        finally:
            await self._release_cloud_shell_title()

        # 失败日志包：主循环的失败分支已按尝试取证，这里补总时限、异常和更新会话这几条
        # 绕过主循环的收尾。必须排在后置脚本之前，脚本可能改动或删掉 debug/ 里的现场。
        if not completed:
            await self._archive_failure_logs(label="本轮")

        await self.run_user_scripts_after()

        history_records = []
        stage_log_paths = []
        stage_directory = None
        inventory_notify = self.cur_user_config.notify.if_send_inventory
        if self.push_log_enabled or inventory_notify:
            try:
                stage_directory = tempfile.TemporaryDirectory(
                    prefix="mas-maaend-stage-"
                )
            except OSError as error:
                logger.warning(f"创建 MaaEnd 节点临时日志目录失败：{error}")
        # 主流程若在创建本次日志记录前就失败，cur_user_log 还没有赋值。
        current_log = getattr(self, "cur_user_log", None)
        for index, (t, log_item) in enumerate(self.cur_user_item.iter_history_logs()):
            if log_item.status == "MaaEnd 正常运行中" or (
                self.stopped_manually
                and log_item is current_log
                and log_item.status == "未开始监看日志"
            ):
                await log_item.set_state(status="任务被用户手动中止")
            was_cancelled = (
                self.stopped_manually
                and log_item is current_log
                and log_item.status == "任务被用户手动中止"
            ) or (log_item.phase == "Update" and log_item.status == "MaaEnd 更新被中止")
            was_skipped = log_item.phase == "Update" and log_item.status == "跳过更新"
            if not log_item.content:
                await log_item.set_state(content=["未捕获到任何日志内容"])
                if not was_cancelled and not was_skipped:
                    await log_item.set_state(status="未捕获到日志")
            data = {}
            message = log_item.status
            try:
                parsed = parse_maaend_statistics(log_item.content)
                data = {
                    key: {
                        "kind": (
                            "keyed_snapshot"
                            if key == "matrix_statistics"
                            else "snapshot"
                        ),
                        "value": value,
                    }
                    for key, value in parsed.items()
                }
                failed_tasks = parse_maaend_failed_tasks(log_item.content)
                if message == "MaaEnd 部分任务执行失败" and failed_tasks:
                    message += f": {'、'.join(failed_tasks)}"
            except Exception as error:
                diagnostic = f"MaaEnd 统计解析失败：{error}"
                logger.opt(exception=True).warning(diagnostic)
                await log_item.append_content(f"\n{diagnostic}\n")
            phase = (
                "更新"
                if log_item.phase == "Update"
                else MAAEND_RUN_MOOD_BOOK.get(log_item.phase, "")
            )
            if phase:
                message = f"[{phase}] {message}"
            record = HistoryWrite(
                time=t.astimezone(UTC4),
                username=self.cur_user_item.name,
                script_name=self.script_info.name,
                status="success"
                if log_item.status == "Success!"
                else "cancelled"
                if was_cancelled
                else "skipped"
                if was_skipped
                else "error",
                message=message,
                logs="".join(log_item.content),
                data=data,
            )
            shot = self._failure_shots.get(log_item.uid)
            if shot is not None and record.status == "error":
                record.attachments.append(
                    HistoryAttachmentInput(
                        path=shot,
                        kind="image",
                        role="failure_screenshot",
                        display_name="失败截图",
                        archive_mode="copy",
                    )
                )
            history_records.append(record)
            if stage_directory is not None:
                log_path = Path(stage_directory.name) / f"{index}.log"
                try:
                    await asyncio.to_thread(
                        log_path.write_text, record.logs, encoding="utf-8"
                    )
                    stage_log_paths.append(log_path)
                except OSError as error:
                    diagnostic = f"写入 MaaEnd 节点临时日志失败：{error}"
                    logger.warning(diagnostic)
                    record.logs += f"\n{diagnostic}\n"

        # ── log_box：节点采集推送（源 = 本次各阶段任务临时日志全文）──
        # MaaEnd 的任务级进度行只在 stdout，不落上游文件；任务临时日志即 stdout
        # 全文落盘产物，直接作为采集源（start_from_end=False 全文采集）。
        # 开关关闭时不创建采集会话；异常兜底后 finish() 仍会收尾落盘并
        # 采集，部分日志中的开始标记聚为失败节点；仅 check 未通过/跳过导致
        # 提前返回的场景无节点。
        if self.push_log_enabled and stage_log_paths:
            await self._append_stage_log_details(stage_log_paths)

        inventory_lines: list[str] = []
        if inventory_notify and stage_log_paths:
            try:
                inventory_lines = self._collect_inventory_report(stage_log_paths)
            except Exception as e:
                logger.opt(exception=True).warning(f"MaaEnd 材料状态采集失败: {e}")

        if stage_directory is not None:
            try:
                stage_directory.cleanup()
            except OSError as error:
                logger.warning(f"清理 MaaEnd 节点临时日志失败：{error}")
        statistics = {
            key: value.value
            for key, value in aggregate_data(
                [
                    HistoryAggregationItem(time=record.time, data=record.data)
                    for record in history_records
                ]
            ).data.items()
        }
        statistics["inventory_report"] = inventory_lines
        statistics["user_info"] = self.cur_user_item.name
        statistics["start_time"] = self.user_start_time.strftime("%Y-%m-%d %H:%M:%S")
        statistics["end_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        statistics["user_result"] = (
            "代理任务全部完成" if completed else self.cur_user_item.result
        )

        success_symbol = "√" if completed else "X"
        pull_count_notify = self.cur_user_config.notify.if_send_statistic and bool(
            statistics.get("pull_count_statistics")
        )
        report_targets = []
        if history_records and (inventory_notify or pull_count_notify):
            report_targets.append(Notify.global_target())
            if self.cur_user_config.notify.enabled:
                report_targets.append(Notify.user_target(self.cur_user_config))

        if inventory_notify and history_records:
            try:
                await Notify.dispatch_task_notification(
                    payload=_format_maaend.build_inventory_payload(
                        title=f"{datetime.now():%m-%d} | {self.cur_user_item.name} 的本轮材料收获",
                        message=statistics,
                    ),
                    targets=report_targets,
                    task_info=self.task_info,
                )
            except Exception as e:
                logger.opt(exception=True).warning(f"养成材料通知推送失败: {e}")

        if history_records:
            try:
                statistics_targets = Notify.statistic_targets(None)
                if not statistics_targets:
                    statistics.pop("matrix_statistics", None)
                if pull_count_notify:
                    statistics_targets = report_targets
                else:
                    statistics.pop("pull_count_statistics", None)
                if statistics_targets and (
                    pull_count_notify or "matrix_statistics" in statistics
                ):
                    await Notify.dispatch_task_notification(
                        payload=_format_maaend.build_statistics_payload(
                            title=f"{datetime.now():%m-%d} |{success_symbol}|  {self.cur_user_item.name} 的自动代理统计报告",
                            message=statistics,
                        ),
                        targets=statistics_targets,
                        task_info=self.task_info,
                    )
            except Exception as e:
                logger.opt(exception=True).warning(f"推送通知时出现异常: {e}")
                await Publisher.send(
                    id=self.task_info.task_id,
                    type="task.notice",
                    data=WSTaskNoticeData(
                        sourceScriptType="MaaEnd",
                        level="error",
                        message=f"推送通知时出现异常: {e}",
                    ),
                )
        if completed:
            if (
                self.cur_user_config.Data.ProxyTimes == 0
                and self.cur_user_config.info.remained_day > 0
            ):
                self.cur_user_config.info.remained_day = (
                    self.cur_user_config.info.remained_day - 1
                )
                await self.cur_user_config.commit()
            self.cur_user_config.Data.ProxyTimes = (
                self.cur_user_config.Data.ProxyTimes + 1
            )
            await self.cur_user_config.commit()
            self.cur_user_config.Data.LastProxyStatus = "成功"
            await self.cur_user_config.commit()
            await self.cur_user_item.set_state(status="完成")
            logger.success(f"账号 {self.cur_user_uid} 的自动代理任务已完成")
        else:
            self.cur_user_config.Data.LastProxyStatus = "失败"
            await self.cur_user_config.commit()
            logger.warning(f"账号 {self.cur_user_uid} 的自动代理任务未完成")
            await self.cur_user_item.set_state(status="异常")

        if history_records:
            if not self.stopped_manually:
                self._replay.attach(history_records)
            await save_history(history_records)

        if completed:
            await Notify.send_notice(
                LocalNotice(
                    title="成功完成一个自动代理任务！",
                    message=f"已完成账号 {self.cur_user_item.name} 的 MaaEnd 自动代理任务",
                    ticker=f"已完成 {self.cur_user_item.name} 的 MaaEnd 自动代理任务",
                    duration_seconds=3,
                )
            )

    async def on_crash(self, exc: BaseException):
        """未捕获异常兜底：记账号结论并推任务通知。

        检查未通过的原因已经由 ``_reject_account`` 推过一次通知，这里不再重复；
        与旧实现一样，通知发送失败不吞掉，交给上层记录。
        """
        await self.cur_user_item.set_state(status="异常")
        if getattr(self, "check_result", "Pass") != "Pass":
            return
        logger.opt(exception=True).warning(f"自动代理任务出现异常: {exc}")
        await Publisher.send(
            id=self.task_info.task_id,
            type="task.notice",
            data=WSTaskNoticeData(
                sourceScriptType="MaaEnd",
                level="error",
                message=f"自动代理任务出现异常: {exc}",
            ),
        )

    def _collect_inventory_report(self, paths: list[Path]) -> list[str]:
        """采集独立材料通知的展示行，并将上游状态写入推送日志。"""

        report = InventoryReport(
            task_names={
                name
                for name, task_name in self.task_name_map.items()
                if task_name == "ProtocolSpace"
            },
            status_messages=self.inventory_status_messages,
        )
        lines: list[str] = []

        def append_inventory(log_type: str, text: str, ts: float) -> None:
            lines.append(f"[{datetime.fromtimestamp(ts):%H:%M:%S}] {text}")
            if self.push_log_enabled and text.startswith("上游报告："):
                # 节点详情素材由本执行器自持，收尾报告按 push_log 读取。
                self._append_push_log(log_type, text, ts)

        pipeline = log_box.LogPipeline()
        pipeline.preprocessors.append(report.select)
        pipeline.add_rule(*INVENTORY_REPORT_RULE)
        pipeline.postprocessors.append(inventory_resolve)
        for path in paths:
            source = log_source.LogSource(path, start_from_end=False)
            source.open()
            for line in source.read_new():
                pipeline.feed(line, timestamp=time())
        for entry in merge_gain_entries(pipeline.finish()):
            if entry.timestamp is None:
                raise ValueError("材料状态报告缺少时间戳")
            append_inventory(entry.log_type, entry.text, entry.timestamp)
        return lines

    async def _append_stage_log_details(self, paths: list[Path]) -> None:
        """阶段日志的读取、后台处理和用户交付归 MaaEnd 收尾流程。"""
        if not self.push_log_enabled or self.push_log_mode == "关闭":
            return
        paths = list(paths)

        def read() -> list[log_box.LogEntry]:
            pipeline = log_box.LogPipeline()
            rewards = TaskRewardReport(
                load_reward_groups(self.maaend_root_path, self.reward_item_labels)
            )
            pipeline.preprocessors.append(maaend_plain_text)
            for rule in MAAEND_PUSH_RULES:
                pipeline.add_rule(*rule)
            pipeline.postprocessors.append(maaend_resolve)
            for path in paths:
                source = log_source.LogSource(path, start_from_end=False)
                source.open()
                lines = source.read_new()
                rewards.add_stage(lines)
                for line in lines:
                    pipeline.feed(line, timestamp=time())
            return [*pipeline.finish(), *rewards.entries()]

        async def deliver() -> None:
            try:
                entries = await asyncio.to_thread(read)
                for entry in entries:
                    self.push_log.append((entry.log_type, entry.text, entry.timestamp))
            except Exception:
                logger.opt(exception=True).warning("MaaEnd 节点采集推送失败")

        task = asyncio.create_task(deliver())
        cancelled = None
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError as error:
                cancelled = error
        task.result()
        if cancelled is not None:
            raise cancelled
