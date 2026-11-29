"""在当前 Windows 桌面定位和关闭 MaaEnd 云网页端窗口。"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TypedDict

CLOUD_SHELL_EXE = Path("cloud-shell", "maaend-cloud.exe")
_WINDOW_CLASS = "MaaEnd.CloudShell"
_TITLE_PREFIX = "MaaEnd CloudShell"
_CLOSE_WAIT_MS = 3_000


class CloudShellWindow(TypedDict):
    """可在宿主和桌面分身之间传递的窗口身份。"""

    hwnd: int
    pid: int
    created_at: float


def _desktop_windows() -> list[int]:
    import win32gui

    windows: list[int] = []

    def collect(hwnd: int, _: None) -> bool:
        windows.append(hwnd)
        return True

    win32gui.EnumWindows(collect, None)
    return windows


def _shell_window_pid(hwnd: int) -> int | None:
    import win32gui
    import win32process

    if win32gui.GetClassName(hwnd) != _WINDOW_CLASS:
        return None
    if not win32gui.GetWindowText(hwnd).startswith(_TITLE_PREFIX):
        return None
    return win32process.GetWindowThreadProcessId(hwnd)[1] or None


def _resolve_path(path: Path) -> Path:
    try:
        return path.resolve()
    except RuntimeError as exc:
        # Python 3.12 遇到循环链接时抛出 RuntimeError。
        raise OSError(f"无法解析路径 {path}") from exc


@contextmanager
def _inspect_process(pid: int) -> Iterator[tuple[Any, Path, float]]:
    import win32api
    import win32con
    import win32process

    # 保留原进程的句柄，查询和等待都指向同一个进程。
    process = win32api.OpenProcess(
        win32con.PROCESS_QUERY_LIMITED_INFORMATION | win32con.SYNCHRONIZE,
        False,
        pid,
    )
    try:
        executable = Path(win32process.GetModuleFileNameEx(process, 0))
        if not executable.is_absolute():
            raise OSError("Windows 未返回完整的进程路径")
        created_at = win32process.GetProcessTimes(process)["CreationTime"].timestamp()
        yield process, _resolve_path(executable), created_at
    finally:
        process.Close()


def _same_running_window(hwnd: int, pid: int, process: Any) -> bool:
    import win32event

    return (
        win32event.WaitForSingleObject(process, 0) == win32event.WAIT_TIMEOUT
        and _shell_window_pid(hwnd) == pid
    )


def find_cloud_shell(root: Path) -> CloudShellWindow | None:
    """当前桌面没有云网页端时返回 None，窗口有歧义时给出处理办法。"""
    try:
        import win32gui
    except ImportError as exc:
        raise RuntimeError(
            "无法读取 Windows 桌面窗口。请检查宿主的 pywin32 安装。"
        ) from exc

    try:
        # MaaEnd 预任务只按类名查找，FindWindow 不区分大小写。
        candidates = [
            hwnd
            for hwnd in _desktop_windows()
            if win32gui.IsWindow(hwnd)
            and win32gui.GetClassName(hwnd).casefold() == _WINDOW_CLASS.casefold()
        ]
        if not candidates:
            return None
        if len(candidates) > 1:
            raise RuntimeError(
                f"当前桌面有 {len(candidates)} 个 MaaEnd 云网页端窗口。"
                "请关闭多余窗口，只保留当前 MaaEnd 安装打开的窗口后重试。"
            )

        (hwnd,) = candidates
        if (pid := _shell_window_pid(hwnd)) is None:
            raise RuntimeError(
                "发现 MaaEnd 云网页端窗口，但无法确认其类名、标题或进程。"
                "请关闭该窗口，再从当前 MaaEnd 安装打开云网页端。"
            )

        expected = _resolve_path(root / CLOUD_SHELL_EXE)
        with _inspect_process(pid) as (process, executable, created_at):
            if executable != expected:
                raise RuntimeError(
                    f"当前桌面有其他 MaaEnd 安装打开的云网页端：{executable}。"
                    f"请关闭该窗口，再从当前安装打开云网页端（{expected}）。"
                )
            if not _same_running_window(hwnd, pid, process):
                raise RuntimeError("核对时 MaaEnd 云网页端窗口已经变化，请重试。")
            return CloudShellWindow(hwnd=hwnd, pid=pid, created_at=created_at)
    except (ImportError, OSError, ValueError, win32gui.error) as exc:
        raise RuntimeError(
            "无法核对当前桌面上的 MaaEnd 云网页端窗口。"
            "请确认该窗口与任务使用同一 Windows 用户和权限，或手动关闭窗口后重试。"
        ) from exc


def close_cloud_shell(root: Path, window: CloudShellWindow) -> bool:
    """复核窗口身份，发送关闭消息，并在确认原进程退出后返回 True。"""
    hwnd = window.get("hwnd")
    pid = window.get("pid")
    created_at = window.get("created_at")
    if (
        type(hwnd) is not int
        or type(pid) is not int
        or type(created_at) not in (int, float)
    ):
        return False

    try:
        import win32con
        import win32event
        import win32gui
    except ImportError:
        return False

    try:
        if hwnd not in _desktop_windows() or _shell_window_pid(hwnd) != pid:
            return False
        expected = _resolve_path(root / CLOUD_SHELL_EXE)
        with _inspect_process(pid) as (process, executable, current_created_at):
            if executable != expected or current_created_at != created_at:
                return False
            if hwnd not in _desktop_windows() or not _same_running_window(
                hwnd, pid, process
            ):
                return False
            win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
            return (
                win32event.WaitForSingleObject(process, _CLOSE_WAIT_MS)
                == win32event.WAIT_OBJECT_0
            )
    except (ImportError, OSError, ValueError, win32gui.error):
        return False


__all__ = [
    "CLOUD_SHELL_EXE",
    "CloudShellWindow",
    "close_cloud_shell",
    "find_cloud_shell",
]
