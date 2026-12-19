#   AUTO-MAS: A Multi-Script, Multi-Config Management and Automation Software
#   Copyright © 2025-2026 AUTO-MAS Team
#
#   This file is part of AUTO-MAS.
#
#   AUTO-MAS is free software: you can redistribute it and/or modify
#   it under the terms of the GNU Affero General Public License as
#   published by the Free Software Foundation, either version 3 of
#   the License, or (at your option) any later version.
#
#   AUTO-MAS is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty of
#   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
#   GNU Affero General Public License for more details.
#
#   You should have received a copy of the GNU Affero General Public License
#   along with AUTO-MAS. If not, see <https://www.gnu.org/licenses/>.
#
#   Contact: DLmaster_361@163.com
"""在桌面分身进程里执行的 MaaEnd 动作。

宿主的分身工作进程收到 ``maaend_*`` 动作后转到这里；本模块在分身进程里运行，
所以只用同步调用。主会话那边的 Python 编排留在执行层，不在这里。

动作名与参数沿用迁入前宿主内置实现的约定，返回值也一样：``(退出码, JSON 文本)``，
文本由宿主原样回传给发起方。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any


def _failure_screenshot(arguments: dict[str, Any]) -> tuple[int, str]:
    """在分身里截失败现场，返回保存路径或空值。"""
    from auto_mas_core.host.services import capture_win32
    from auto_mas_core.host.task_failure_capture_core import FailureCapture

    from .auto_proxy import AutoProxyTask

    hwnd = AutoProxyTask.find_failure_window(Path(str(arguments["game_path"])))
    screenshot = None
    if hwnd is not None:
        image = asyncio.run(capture_win32(hwnd))
        screenshot = FailureCapture(stopped=lambda: False).save(
            image, dir_name="maaend-failure"
        )
    return 0, json.dumps(str(screenshot) if screenshot else None)


def _cloud_shell(action: str, arguments: dict[str, Any]) -> tuple[int, str]:
    from .tools.cloud_shell import (
        bind_cloud_shell,
        close_cloud_shell,
        find_cloud_shell,
        restore_cloud_shell_title,
    )

    root = Path(arguments["root"])
    if action == "maaend_cloud_shell_find":
        return 0, json.dumps(find_cloud_shell(root))
    if action == "maaend_cloud_shell_bind":
        return 0, json.dumps(
            bind_cloud_shell(root, arguments["window"], arguments["title"])
        )
    if action == "maaend_cloud_shell_restore":
        return 0, json.dumps(restore_cloud_shell_title(root, arguments["binding"]))
    return 0, json.dumps(close_cloud_shell(root, arguments["window"]))


def run_action(
    action: str,
    arguments: dict[str, Any],
    *,
    on_log: Callable[[str], None] | None = None,
    on_restart: Callable[[], Awaitable[None]] | None = None,
) -> tuple[int, str]:
    """按动作名执行并在分身进程里返回结果。"""
    if action == "maaend_failure_screenshot":
        return _failure_screenshot(arguments)
    if action in {
        "maaend_cloud_shell_find",
        "maaend_cloud_shell_bind",
        "maaend_cloud_shell_restore",
        "maaend_cloud_shell_close",
    }:
        return _cloud_shell(action, arguments)
    raise RuntimeError(f"未实现的 MaaEnd 分身动作: {action}")


__all__ = ["run_action"]
