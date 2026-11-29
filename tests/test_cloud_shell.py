"""用 Windows 接口替身检查云网页端的窗口归属、标题与关闭行为。"""

import ctypes
import json
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from auto_mas_maaend_adapter.tools.cloud_shell import (
    CLOUD_SHELL_EXE,
    bind_cloud_shell,
    close_cloud_shell,
    find_cloud_shell,
    restore_cloud_shell_title,
)

_HWND = 321
_PID = 765
_CREATED = datetime(2026, 9, 1, 9, 30, 0, 123_000, tzinfo=UTC)
_BOUND_TITLE = "MaaEnd CloudShell - 托管测试-a639330d"
_WM_CLOSE = 0x10
_WM_SETTEXT = 0x0C
_WAIT_TIMEOUT = 258
_QUERY_AND_WAIT = 0x1000 | 0x100000


class _WindowsError(Exception):
    pass


@dataclass
class _Window:
    pid: int = _PID
    thread: int = 123
    class_name: str = "MaaEnd.CloudShell"
    title: str = "MaaEnd CloudShell - MaaEnd"
    on_desktop: bool = True


@dataclass
class _Process:
    executable: Path
    created: datetime = _CREATED
    exited: bool = False
    exits_on_close: bool = True


@pytest.fixture
def desktop(monkeypatch, tmp_path):
    root = tmp_path / "MaaEnd"
    windows = {_HWND: _Window()}
    processes = {_PID: _Process(root / "cloud-shell" / "maaend-cloud.exe")}
    handles = []

    def enum_windows(callback, data):
        for hwnd, window in windows.items():
            if window.on_desktop and not callback(hwnd, data):
                break

    def open_process(_access, _inherit, pid):
        handle = SimpleNamespace(process=processes[pid], Close=Mock())
        handles.append(handle)
        return handle

    def post_message(hwnd, _message, _wparam, _lparam):
        process = processes[windows[hwnd].pid]
        process.exited = process.exits_on_close

    gui = SimpleNamespace(
        EnumWindows=Mock(side_effect=enum_windows),
        IsWindow=lambda hwnd: hwnd in windows,
        GetClassName=lambda hwnd: windows[hwnd].class_name,
        GetWindowText=lambda hwnd: windows[hwnd].title,
        PostMessage=Mock(side_effect=post_message),
        error=_WindowsError,
    )
    api = SimpleNamespace(OpenProcess=Mock(side_effect=open_process))
    process = SimpleNamespace(
        GetWindowThreadProcessId=lambda hwnd: (windows[hwnd].thread, windows[hwnd].pid),
        GetModuleFileNameEx=Mock(
            side_effect=lambda handle, _: str(handle.process.executable)
        ),
        GetProcessTimes=lambda handle: {"CreationTime": handle.process.created},
    )
    event = SimpleNamespace(
        WAIT_OBJECT_0=0,
        WAIT_TIMEOUT=_WAIT_TIMEOUT,
        WaitForSingleObject=Mock(
            side_effect=lambda handle, _: 0 if handle.process.exited else _WAIT_TIMEOUT
        ),
    )
    for name, module in {
        "win32api": api,
        "win32con": SimpleNamespace(
            PROCESS_QUERY_LIMITED_INFORMATION=0x1000,
            SYNCHRONIZE=0x100000,
            WM_CLOSE=_WM_CLOSE,
        ),
        "win32event": event,
        "win32gui": gui,
        "win32process": process,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)

    return SimpleNamespace(
        root=root,
        windows=windows,
        processes=processes,
        handles=handles,
        gui=gui,
        api=api,
        process=process,
        wait=event.WaitForSingleObject,
    )


@pytest.fixture
def user32(desktop, monkeypatch):
    last_error = 0

    def set_last_error(value):
        nonlocal last_error
        last_error = value

    def read_title(hwnd, buffer, capacity):
        title = desktop.windows[hwnd].title[: capacity - 1]
        buffer.value = title
        return len(title)

    def send_title(hwnd, _message, _wparam, title, _flags, _timeout, result):
        desktop.windows[hwnd].title = title
        ctypes.cast(result, ctypes.POINTER(ctypes.c_size_t))[0] = 1
        return 1

    api = SimpleNamespace(
        GetWindowTextLengthW=Mock(
            side_effect=lambda hwnd: len(desktop.windows[hwnd].title)
        ),
        GetWindowTextW=Mock(side_effect=read_title),
        SendMessageTimeoutW=Mock(side_effect=send_title),
    )
    monkeypatch.setattr(ctypes, "WinDLL", Mock(return_value=api), raising=False)
    monkeypatch.setattr(ctypes, "set_last_error", set_last_error, raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: last_error, raising=False)
    monkeypatch.setattr(ctypes, "WinError", lambda error: OSError(error), raising=False)
    return api


def test_find_ignores_other_window_classes_and_processes_without_windows(desktop):
    desktop.windows[_HWND].class_name = "Chrome_WidgetWin_1"
    assert find_cloud_shell(desktop.root) is None
    desktop.api.OpenProcess.assert_not_called()


def test_find_returns_window_identity_as_json(desktop):
    assert CLOUD_SHELL_EXE == Path("cloud-shell", "maaend-cloud.exe")
    window = find_cloud_shell(desktop.root / "subdirectory" / "..")
    assert json.loads(json.dumps(window)) == {
        "hwnd": _HWND,
        "pid": _PID,
        "created_at": _CREATED.timestamp(),
    }
    assert type(window["created_at"]) is float
    desktop.handles[0].Close.assert_called_once_with()


def test_find_rejects_multiple_windows_even_if_only_one_title_matches(desktop):
    desktop.windows[_HWND + 1] = _Window(title="自定义标题")
    with pytest.raises(RuntimeError, match="2 个 MaaEnd 云网页端窗口.*请关闭多余窗口"):
        find_cloud_shell(desktop.root)
    desktop.api.OpenProcess.assert_not_called()


@pytest.mark.parametrize(
    "changes", [{"title": "自定义标题"}, {"class_name": "maaend.cloudshell"}]
)
def test_find_rejects_class_candidates_that_mxu_cannot_bind(desktop, changes):
    desktop.windows[_HWND] = _Window(**changes)
    with pytest.raises(RuntimeError, match="无法确认.*请关闭该窗口"):
        find_cloud_shell(desktop.root)


def test_find_rejects_other_installation_with_same_filename(desktop, tmp_path):
    other = tmp_path / "other" / CLOUD_SHELL_EXE
    desktop.processes[_PID].executable = other
    with pytest.raises(RuntimeError, match="其他 MaaEnd 安装.*请关闭该窗口") as error:
        find_cloud_shell(desktop.root)
    assert str(other) in str(error.value)
    desktop.handles[0].Close.assert_called_once_with()


def test_find_reports_access_denied_as_an_actionable_error(desktop):
    desktop.api.OpenProcess.side_effect = _WindowsError("access denied")
    with pytest.raises(RuntimeError, match="无法核对.*手动关闭窗口后重试"):
        find_cloud_shell(desktop.root)


def test_bind_round_trips_as_json_and_restores_full_title(desktop, user32):
    original = "MaaEnd CloudShell - " + "原标题" * 200
    desktop.windows[_HWND].title = original
    window = find_cloud_shell(desktop.root)
    desktop.windows[_HWND + 1] = _Window(pid=_PID + 1)

    binding = bind_cloud_shell(desktop.root, window, _BOUND_TITLE)

    assert json.loads(json.dumps(binding)) == {
        "window": window,
        "original_title": original,
        "title": _BOUND_TITLE,
    }
    assert desktop.windows[_HWND].title == _BOUND_TITLE
    assert desktop.windows[_HWND + 1].title == _Window().title
    assert user32.GetWindowTextW.call_count == 2
    hwnd, message, wparam, title, flags, timeout, _ = (
        user32.SendMessageTimeoutW.call_args.args
    )
    assert (hwnd, message, wparam, title) == (_HWND, _WM_SETTEXT, 0, _BOUND_TITLE)
    assert flags & 0x02 and flags & 0x20  # 目标无响应或窗口被销毁时返回。
    assert not flags & 0x08  # 目标仍处理消息时也要限制等待时间。
    assert 0 < timeout <= 5_000
    assert desktop.handles[-1].process is desktop.processes[_PID]
    desktop.handles[-1].Close.assert_called_once_with()

    assert (
        restore_cloud_shell_title(desktop.root, json.loads(json.dumps(binding))) is True
    )
    assert desktop.windows[_HWND].title == original
    assert user32.SendMessageTimeoutW.call_args.args[:4] == (
        _HWND,
        _WM_SETTEXT,
        0,
        original,
    )
    user32.SendMessageTimeoutW.reset_mock()
    assert restore_cloud_shell_title(desktop.root, binding) is False
    user32.SendMessageTimeoutW.assert_not_called()


@pytest.mark.parametrize("title", ["自定义标题", _BOUND_TITLE + chr(0) + "尾巴"])
def test_bind_rejects_invalid_titles(desktop, user32, title):
    window = find_cloud_shell(desktop.root)
    with pytest.raises(RuntimeError, match="绑定标题必须以 MaaEnd CloudShell 开头"):
        bind_cloud_shell(desktop.root, window, title)
    user32.SendMessageTimeoutW.assert_not_called()


def test_bind_reports_title_read_without_permission(desktop, user32):
    window = find_cloud_shell(desktop.root)

    def deny(*_):
        ctypes.set_last_error(5)
        return 0

    user32.GetWindowTextW.side_effect = deny
    with pytest.raises(RuntimeError, match="无法读取.*权限"):
        bind_cloud_shell(desktop.root, window, _BOUND_TITLE)
    user32.SendMessageTimeoutW.assert_not_called()
    desktop.handles[-1].Close.assert_called_once_with()


@pytest.mark.parametrize(
    "error, reason", [(5, "拒绝修改.*权限"), (1460, "超时"), (0, "无响应")]
)
def test_bind_reports_window_message_failure(desktop, user32, error, reason):
    window = find_cloud_shell(desktop.root)

    def fail(*_):
        ctypes.set_last_error(error)
        return 0

    user32.SendMessageTimeoutW.side_effect = fail
    with pytest.raises(RuntimeError, match=reason):
        bind_cloud_shell(desktop.root, window, _BOUND_TITLE)
    user32.SendMessageTimeoutW.assert_called_once()
    assert desktop.windows[_HWND].title == _Window().title
    desktop.handles[-1].Close.assert_called_once_with()


def test_bind_checks_window_message_result_and_reads_back_title(desktop, user32):
    window = find_cloud_shell(desktop.root)
    user32.SendMessageTimeoutW.side_effect = lambda *_: 1
    with pytest.raises(RuntimeError, match="未接受窗口标题修改"):
        bind_cloud_shell(desktop.root, window, _BOUND_TITLE)

    def accepts_without_changing(*args):
        ctypes.cast(args[-1], ctypes.POINTER(ctypes.c_size_t))[0] = 1
        return 1

    user32.SendMessageTimeoutW.side_effect = accepts_without_changing
    with pytest.raises(RuntimeError, match="读回.*标题不一致"):
        bind_cloud_shell(desktop.root, window, _BOUND_TITLE)


def test_bind_rolls_back_after_title_readback_fails_temporarily(desktop, user32):
    window = find_cloud_shell(desktop.root)
    actual_read = user32.GetWindowTextW.side_effect

    def read(*args):
        if user32.GetWindowTextW.call_count == 2:
            ctypes.set_last_error(5)
            return 0
        return actual_read(*args)

    user32.GetWindowTextW.side_effect = read
    with pytest.raises(RuntimeError, match="无法读取.*权限"):
        bind_cloud_shell(desktop.root, window, _BOUND_TITLE)
    assert user32.SendMessageTimeoutW.call_count == 2
    assert desktop.windows[_HWND].title == _Window().title


@pytest.mark.parametrize("replacement", [_Window(pid=_PID + 1), _Window(thread=124)])
def test_bind_rechecks_window_after_opening_its_process(desktop, user32, replacement):
    window = find_cloud_shell(desktop.root)

    def replace_window(handle, _):
        desktop.windows[_HWND] = replacement
        return str(handle.process.executable)

    desktop.process.GetModuleFileNameEx.side_effect = replace_window
    with pytest.raises(RuntimeError, match="窗口.*变化"):
        bind_cloud_shell(desktop.root, window, _BOUND_TITLE)
    user32.SendMessageTimeoutW.assert_not_called()


def test_bind_detects_recycled_handle_even_when_title_readback_would_match(
    desktop, user32
):
    window = find_cloud_shell(desktop.root)
    send = user32.SendMessageTimeoutW.side_effect

    def replace_while_sending(*args):
        result = send(*args)
        desktop.processes[_PID].exited = True
        desktop.processes[_PID] = _Process(
            desktop.root / CLOUD_SHELL_EXE,
            created=_CREATED.replace(microsecond=234_000),
        )
        desktop.windows[_HWND] = _Window(title=_BOUND_TITLE)
        return result

    user32.SendMessageTimeoutW.side_effect = replace_while_sending
    with pytest.raises(RuntimeError, match="窗口.*变化"):
        bind_cloud_shell(desktop.root, window, _BOUND_TITLE)
    user32.SendMessageTimeoutW.assert_called_once()
    assert desktop.windows[_HWND].title == _BOUND_TITLE


@pytest.mark.parametrize("changed", ["pid", "time", "path", "desktop", "title"])
def test_restore_ignores_other_installations_recycled_windows_and_user_titles(
    desktop, user32, tmp_path, changed
):
    window = find_cloud_shell(desktop.root)
    binding = bind_cloud_shell(desktop.root, window, _BOUND_TITLE)
    user32.SendMessageTimeoutW.reset_mock()
    # 另一个窗口即使标题相同，也不能用来恢复。
    desktop.windows[_HWND + 1] = _Window(title=_BOUND_TITLE, pid=_PID + 1)
    current = desktop.windows[_HWND]
    if changed == "pid":
        desktop.windows[_HWND] = _Window(title=_BOUND_TITLE, pid=_PID + 1)
    elif changed == "time":
        desktop.processes[_PID] = _Process(
            desktop.root / CLOUD_SHELL_EXE,
            created=_CREATED.replace(microsecond=234_000),
        )
    elif changed == "path":
        desktop.processes[_PID].executable = tmp_path / "other" / CLOUD_SHELL_EXE
    elif changed == "desktop":
        current.on_desktop = False
    elif changed == "title":
        current.title = "MaaEnd CloudShell - 用户改过的标题"

    assert restore_cloud_shell_title(desktop.root, binding) is False
    user32.SendMessageTimeoutW.assert_not_called()
    assert desktop.windows[_HWND + 1].title == _BOUND_TITLE


def test_close_sends_only_wm_close_to_verified_window_and_waits_on_its_process(desktop):
    window = json.loads(json.dumps(find_cloud_shell(desktop.root)))
    desktop.windows[_HWND + 1] = _Window(pid=_PID + 1)
    desktop.processes[_PID + 1] = _Process(desktop.root / CLOUD_SHELL_EXE)
    desktop.wait.reset_mock()
    desktop.api.OpenProcess.reset_mock()

    assert close_cloud_shell(desktop.root, window) is True

    desktop.api.OpenProcess.assert_called_once_with(_QUERY_AND_WAIT, False, _PID)
    desktop.gui.PostMessage.assert_called_once_with(_HWND, _WM_CLOSE, 0, 0)
    handle = desktop.handles[-1]
    assert 0 < desktop.wait.call_args.args[1] <= 5_000
    assert desktop.wait.call_args_list == [
        call(handle, 0),
        call(handle, desktop.wait.call_args.args[1]),
    ]
    handle.Close.assert_called_once_with()
    assert not desktop.processes[_PID + 1].exited


@pytest.mark.parametrize(
    "changed", ["pid", "time", "path", "desktop", "class", "title"]
)
def test_close_refuses_changed_window_or_process(desktop, tmp_path, changed):
    window = find_cloud_shell(desktop.root)
    current = desktop.windows[_HWND]
    process = desktop.processes[_PID]
    if changed == "pid":
        current.pid += 1
    elif changed == "time":
        process.created = _CREATED.replace(microsecond=234_000)
    elif changed == "path":
        process.executable = tmp_path / "other" / CLOUD_SHELL_EXE
    elif changed == "desktop":
        current.on_desktop = False
    elif changed == "class":
        current.class_name = "Chrome_WidgetWin_1"
    elif changed == "title":
        current.title = "自定义标题"

    assert close_cloud_shell(desktop.root, window) is False
    desktop.gui.PostMessage.assert_not_called()


@pytest.mark.parametrize("changes", [{"pid": _PID + 1}, {"on_desktop": False}])
def test_close_rechecks_window_after_process_queries(desktop, changes):
    window = find_cloud_shell(desktop.root)

    def query_image(handle, _):
        desktop.windows[_HWND] = _Window(**changes)
        return str(handle.process.executable)

    desktop.process.GetModuleFileNameEx.side_effect = query_image
    assert close_cloud_shell(desktop.root, window) is False
    desktop.gui.PostMessage.assert_not_called()


def test_close_refuses_when_process_identity_cannot_be_queried(desktop):
    window = find_cloud_shell(desktop.root)
    desktop.api.OpenProcess.side_effect = _WindowsError("access denied")
    assert close_cloud_shell(desktop.root, window) is False
    desktop.gui.PostMessage.assert_not_called()


def test_close_returns_false_on_send_denied(desktop):
    window = find_cloud_shell(desktop.root)
    desktop.gui.PostMessage.side_effect = _WindowsError("access denied")
    desktop.wait.reset_mock()

    assert close_cloud_shell(desktop.root, window) is False
    desktop.gui.PostMessage.assert_called_once_with(_HWND, _WM_CLOSE, 0, 0)
    desktop.wait.assert_called_once_with(desktop.handles[-1], 0)
    desktop.handles[-1].Close.assert_called_once_with()


def test_close_returns_false_if_process_does_not_exit(desktop):
    window = find_cloud_shell(desktop.root)
    desktop.processes[_PID].exits_on_close = False

    assert close_cloud_shell(desktop.root, window) is False
    desktop.gui.PostMessage.assert_called_once_with(_HWND, _WM_CLOSE, 0, 0)
    assert 0 < desktop.wait.call_args.args[1] <= 5_000
    desktop.handles[-1].Close.assert_called_once_with()
