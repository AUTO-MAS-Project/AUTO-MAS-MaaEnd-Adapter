"""在当前 Windows 桌面定位、绑定和关闭 MaaEnd 云网页端窗口。"""

from __future__ import annotations

import ctypes
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import wintypes
from pathlib import Path
from typing import Any, TypedDict

CLOUD_SHELL_EXE = Path("cloud-shell", "maaend-cloud.exe")
_WINDOW_CLASS = "MaaEnd.CloudShell"
_TITLE_PREFIX = "MaaEnd CloudShell"
_CLOSE_WAIT_MS = 3_000
_TITLE_WAIT_MS = 2_000
_WM_SETTEXT = 0x000C
_SMTO_BLOCK = 0x0001
_SMTO_ABORTIFHUNG = 0x0002
_SMTO_ERRORONEXIT = 0x0020
_ERROR_ACCESS_DENIED = 5
_ERROR_TIMEOUT = 1460


class CloudShellWindow(TypedDict):
    """可在宿主和桌面分身之间传递的窗口身份。"""

    hwnd: int
    pid: int
    created_at: float


class CloudShellBinding(TypedDict):
    """窗口身份和改名前后的标题，可通过 JSON 传递。"""

    window: CloudShellWindow
    original_title: str
    title: str


class _WindowTitles:
    def __init__(self) -> None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.length = user32.GetWindowTextLengthW
        self.length.argtypes = (wintypes.HWND,)
        self.length.restype = ctypes.c_int
        self.text = user32.GetWindowTextW
        self.text.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        self.text.restype = ctypes.c_int
        self.send = user32.SendMessageTimeoutW
        self.send.argtypes = (
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPCWSTR,  # WM_SETTEXT 的 LPARAM 指向 Unicode 字符串。
            wintypes.UINT,
            wintypes.UINT,
            ctypes.POINTER(ctypes.c_size_t),
        )
        self.send.restype = ctypes.c_ssize_t

    def read(self, hwnd: int) -> str:
        # 读取其他进程的窗口标题不会等待窗口处理消息。
        ctypes.set_last_error(0)
        length = self.length(hwnd)
        if not length and (error := ctypes.get_last_error()):
            raise ctypes.WinError(error)
        # 多留一个字符，避免两次调用之间标题变长时把截断值当作原标题。
        buffer = ctypes.create_unicode_buffer(length + 2)
        ctypes.set_last_error(0)
        copied = self.text(hwnd, buffer, len(buffer))
        if not copied and (error := ctypes.get_last_error()):
            raise ctypes.WinError(error)
        if copied >= len(buffer) - 1:
            raise RuntimeError("读取时 MaaEnd 云网页端窗口标题发生变化，请重试。")
        return buffer.value

    def set(self, hwnd: int, title: str) -> None:
        # Windows 会跨进程传递 WM_SETTEXT 的字符串。调用结束后检查窗口的返回值。
        result = ctypes.c_size_t()
        ctypes.set_last_error(0)
        sent = self.send(
            hwnd,
            _WM_SETTEXT,
            0,
            title,
            _SMTO_BLOCK | _SMTO_ABORTIFHUNG | _SMTO_ERRORONEXIT,
            _TITLE_WAIT_MS,
            ctypes.byref(result),
        )
        if not sent:
            error = ctypes.get_last_error()
            if error == _ERROR_TIMEOUT:
                raise RuntimeError(
                    "等待 MaaEnd 云网页端修改窗口标题超时，请确认窗口能响应后重试。"
                )
            if error == _ERROR_ACCESS_DENIED:
                raise RuntimeError(
                    "Windows 拒绝修改 MaaEnd 云网页端窗口标题，请确认任务与窗口权限一致。"
                )
            if error:
                raise ctypes.WinError(error)
            raise RuntimeError(
                "未能修改 MaaEnd 云网页端窗口标题，窗口可能无响应或已关闭。"
            )
        if result.value != 1:
            raise RuntimeError(
                "MaaEnd 云网页端未接受窗口标题修改，请重新打开窗口后重试。"
            )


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


def _window_identity(window: object) -> CloudShellWindow | None:
    if not isinstance(window, dict):
        return None
    hwnd, pid, created_at = (
        window.get("hwnd"),
        window.get("pid"),
        window.get("created_at"),
    )
    if (
        type(hwnd) is not int
        or hwnd <= 0
        or type(pid) is not int
        or pid <= 0
        or type(created_at) not in (int, float)
    ):
        return None
    return CloudShellWindow(hwnd=hwnd, pid=pid, created_at=created_at)


def _valid_cloud_shell_title(title: object) -> bool:
    return (
        isinstance(title, str)
        and title.startswith(_TITLE_PREFIX)
        and "\x00" not in title
    )


def _change_cloud_shell_title(
    root: Path,
    window: CloudShellWindow,
    title: str,
    *,
    expected_title: str | None = None,
) -> str:
    try:
        import win32event
        import win32gui
        import win32process
    except ImportError as exc:
        raise RuntimeError(
            "无法读取 Windows 桌面窗口。请检查宿主的 pywin32 安装。"
        ) from exc

    hwnd, pid = window["hwnd"], window["pid"]

    def window_thread() -> int:
        if (
            hwnd in _desktop_windows()
            and win32gui.IsWindow(hwnd)
            and win32gui.GetClassName(hwnd) == _WINDOW_CLASS
        ):
            thread, current_pid = win32process.GetWindowThreadProcessId(hwnd)
            if thread and current_pid == pid:
                return thread
        raise RuntimeError(
            "MaaEnd 云网页端窗口已变化或不在当前桌面，请重新打开窗口后重试。"
        )

    windows_errors = (ImportError, OSError, ValueError, win32gui.error)
    try:
        thread = window_thread()
        expected = _resolve_path(root / CLOUD_SHELL_EXE)
        with _inspect_process(pid) as (process, executable, created_at):
            if executable != expected:
                raise RuntimeError(
                    f"MaaEnd 云网页端不属于当前安装。窗口程序为 {executable}，预期为 {expected}。"
                )
            if created_at != window["created_at"]:
                raise RuntimeError(
                    "MaaEnd 云网页端窗口的进程已变化，请重新打开窗口后重试。"
                )
            titles = _WindowTitles()

            def check_window() -> None:
                if (
                    window_thread() != thread
                    or win32event.WaitForSingleObject(process, 0)
                    != win32event.WAIT_TIMEOUT
                ):
                    raise RuntimeError("核对时 MaaEnd 云网页端窗口已经变化，请重试。")

            def verified_title() -> str:
                check_window()
                current = titles.read(hwnd)
                check_window()
                return current

            original = verified_title()
            if not _valid_cloud_shell_title(original) or (
                expected_title is not None and original != expected_title
            ):
                raise RuntimeError(
                    "MaaEnd 云网页端窗口标题已变化，请重新打开窗口后重试。"
                )
            if original == title:
                raise RuntimeError("MaaEnd 云网页端绑定标题必须和当前窗口标题不同。")
            try:
                titles.set(hwnd, title)
                if verified_title() != title:
                    raise RuntimeError(
                        "读回的 MaaEnd 云网页端窗口标题与设置的标题不一致，请重试。"
                    )
            except (RuntimeError, *windows_errors):
                if expected_title is None:
                    # 绑定失败时调用方拿不到原标题。若本次标题已生效，尝试还原。
                    try:
                        if verified_title() == title:
                            titles.set(hwnd, original)
                    except (RuntimeError, *windows_errors):
                        pass
                raise
            return original
    except windows_errors as exc:
        raise RuntimeError(
            "无法读取或修改 MaaEnd 云网页端窗口。"
            "请确认该窗口与任务使用同一 Windows 用户和权限，或重新打开窗口后重试。"
        ) from exc


def bind_cloud_shell(
    root: Path, window: CloudShellWindow, title: str
) -> CloudShellBinding:
    """为已核对的窗口设置调用方生成的唯一标题。"""
    if not _valid_cloud_shell_title(title):
        raise RuntimeError(f"绑定标题必须以 {_TITLE_PREFIX} 开头，且不能包含空字符。")
    if (identity := _window_identity(window)) is None:
        raise RuntimeError("无法绑定 MaaEnd 云网页端窗口，预检返回的窗口身份无效。")
    original_title = _change_cloud_shell_title(root, identity, title)
    return CloudShellBinding(
        window=identity, original_title=original_title, title=title
    )


def restore_cloud_shell_title(root: Path, binding: CloudShellBinding) -> bool:
    """仅在窗口身份和绑定标题都匹配时还原标题。"""
    if not isinstance(binding, dict):
        return False
    window = _window_identity(binding.get("window"))
    original_title, title = binding.get("original_title"), binding.get("title")
    if (
        window is None
        or not _valid_cloud_shell_title(original_title)
        or not _valid_cloud_shell_title(title)
    ):
        return False
    try:
        _change_cloud_shell_title(root, window, original_title, expected_title=title)
    except RuntimeError:
        return False
    return True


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
    "CloudShellBinding",
    "CloudShellWindow",
    "bind_cloud_shell",
    "close_cloud_shell",
    "find_cloud_shell",
    "restore_cloud_shell_title",
]
