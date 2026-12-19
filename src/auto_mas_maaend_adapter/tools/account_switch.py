#   AUTO-MAS: A Multi-Script, Multi-Config Management and Automation Software
#   Copyright © 2025-2026 AUTO-MAS Team

#   This file is part of AUTO-MAS.

#   AUTO-MAS is free software: you can redistribute it and/or modify
#   it under the terms of the GNU Affero General Public License as
#   published by the Free Software Foundation, either version 3 of
#   the License, or (at your option) any later version.

#   AUTO-MAS is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty of
#   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
#   GNU Affero General Public License for more details.

#   You should have received a copy of the GNU Affero General Public License
#   along with AUTO-MAS. If not, see <https://www.gnu.org/licenses/>.


"""MaaEnd 内置账号切换任务配置。"""

import re
from pathlib import Path
from typing import Any

from maafw_interface.interface import load_interface_model
from maafw_interface.interface.task_config import build_task_option_maps


def switch_options(account_id: str, controller: str, root: Path):
    """按已安装 PI 的选项分支和输入校验规则构造切号参数。"""
    if not account_id:
        return {}
    if controller not in ("Win32-Front", "ADB"):
        raise ValueError("云终末地使用当前登录账号，请清空账号 ID")
    interface = load_interface_model(root)
    if not any(
        t.name == "AccountSwitch" and (not t.controller or controller in t.controller)
        for t in interface.task
    ):
        raise ValueError("当前 MaaEnd 控制器不支持账号切换")
    options = build_task_option_maps(interface).get("AccountSwitch", {})
    selector = options.get("AccountSwitchMatchMode")
    if not selector or selector.type != "select":
        raise ValueError("当前 MaaEnd 缺少账号切换方式")
    # 先验证完整脱敏账号，只有纯数字输入才允许取末四位。
    for mode in ("Email", "LastFourDigits"):
        value = account_id
        if mode == "LastFourDigits":
            if not (
                account_id.isascii() and account_id.isdigit() and len(account_id) >= 4
            ):
                continue
            value = account_id[-4:]
        key = "AccountSwitch" + mode
        option = options.get(key)
        if (
            not option
            or option.type != "input"
            or not any(
                case.name == mode and key in (case.option or [])
                for case in selector.cases or []
            )
        ):
            continue
        field = next((item for item in option.inputs or [] if item.name == mode), None)
        if not field or not field.verify:
            continue
        try:
            if not re.fullmatch(field.verify, value, re.ASCII):
                continue
        except re.error as exc:
            raise ValueError("当前 MaaEnd 账号校验规则无效") from exc
        return {
            "AccountSwitchMatchMode": {"type": "select", "value": mode},
            key: {"type": "input", "values": {mode: value}},
        }
    raise ValueError(
        "当前 MaaEnd 不支持此账号格式，请核对手机号、末四位数字或游戏内显示的脱敏账号"
    )


def replace_account_switch_task(
    tasks: list[dict[str, Any]],
    account_id: str,
    controller_type: str,
    task_id: str,
    root: Path,
) -> None:
    """按当前账号设置唯一的 MaaEnd 切号任务。"""

    tasks[:] = [task for task in tasks if task.get("taskName") != "AccountSwitch"]
    if not account_id:
        return

    tasks.insert(
        0,
        {
            "id": task_id,
            "taskName": "AccountSwitch",
            "enabled": True,
            "enabledByController": {controller_type: True},
            "optionValues": switch_options(account_id, controller_type, root),
        },
    )
