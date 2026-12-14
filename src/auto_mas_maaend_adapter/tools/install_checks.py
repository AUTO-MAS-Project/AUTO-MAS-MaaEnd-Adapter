"""专项迁移回调的取消与路径检查；复用 SDK 的公共文件判定。"""

import threading
from pathlib import Path

from auto_mas_core.host.services import script_install
from auto_mas_core.host.utils import update_files


def check_cancel(cancelled: threading.Event) -> None:
    if cancelled.is_set():
        raise InterruptedError("更新已取消")


def reject_link(path: Path) -> None:
    if update_files.is_link_or_reparse(path):
        raise script_install.InstallUnsafeError(
            "安装目录包含链接或重解析点，不能自动更新"
        )
