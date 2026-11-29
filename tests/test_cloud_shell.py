"""用 Windows 接口替身检查云网页端的窗口归属和关闭行为。"""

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
    close_cloud_shell,
    find_cloud_shell,
)

_HWND = 321
_PID = 765
_CREATED = datetime(2026, 9, 1, 9, 30, 0, 123_000, tzinfo=UTC)
_WM_CLOSE = 0x10
_WAIT_TIMEOUT = 258
_QUERY_AND_WAIT = 0x1000 | 0x100000


class _WindowsError(Exception):
    pass


@dataclass
class _Window:
    pid: int = _PID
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
        GetWindowThreadProcessId=lambda hwnd: (123, windows[hwnd].pid),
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
