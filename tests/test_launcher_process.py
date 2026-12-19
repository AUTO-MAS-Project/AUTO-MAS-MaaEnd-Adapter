"""原生启动交给安装的 PI，绑定时只应有一个启动方。"""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from maafw_interface.interface.models import MaaFWInterface

from auto_mas_maaend_adapter import auto_proxy
from auto_mas_maaend_adapter.tools import account_switch
from auto_mas_maaend_adapter.tools.account_switch import switch_options


@pytest.mark.parametrize(
    "value,mode,expected",
    [
        ("13800001234", "LastFourDigits", "1234"),
        ("138****1234", "Email", "138****1234"),
        ("ab*****ef@gmail.com", "Email", "ab*****ef@gmail.com"),
    ],
)
def test_switch(value, mode, expected, installed_pi):
    result = switch_options(value, "Win32-Front", Path())
    assert result["AccountSwitchMatchMode"]["value"] == mode
    assert result["AccountSwitch" + mode]["values"][mode] == expected


@pytest.mark.parametrize(
    "controller,value",
    [
        ("CloudWeb", "1234"),
        ("CloudADB", "1234"),
        ("Win32-Front", "invalid1234"),
        ("ADB", "**"),
    ],
)
def test_no_guessing(controller, value, installed_pi):
    with pytest.raises(ValueError):
        switch_options(value, controller, Path())
    assert not switch_options("", controller, Path())


async def test_bound_client_uses_only_device(tmp_path, monkeypatch):
    from auto_mas_maaend_adapter.config.binding import GameManager

    monkeypatch.setattr(
        GameManager, "game_type_key", lambda game: "hypergryph_launcher"
    )
    game = SimpleNamespace(
        info=SimpleNamespace(
            type="client", channel="CN", path=tmp_path / "Endfield.exe"
        )
    )
    device = SimpleNamespace(open=AsyncMock(), control=SimpleNamespace(config=game))
    worker = SimpleNamespace(
        device=device,
        _native_launch=AsyncMock(),
        script_config=SimpleNamespace(
            Game=SimpleNamespace(ControllerType="Win32-Front", WaitTime=60)
        ),
    )
    monkeypatch.setattr(auto_proxy, "_pc_client", lambda path: "target")
    monkeypatch.setattr(auto_proxy, "wait_process_window_ready", AsyncMock())
    await auto_proxy.AutoProxyTask._start_game(worker)
    device.open.assert_awaited_once_with()
    worker._native_launch.assert_not_awaited()
    monkeypatch.setattr(GameManager, "game_type_key", lambda game: "win_process")
    with pytest.raises(ValueError):
        await auto_proxy.AutoProxyTask._start_game(worker)
    device.open.assert_awaited_once()


@pytest.fixture
def installed_pi(monkeypatch):
    options = {"AccountSwitchMatchMode": {"type": "select", "cases": []}}
    for mode, rule in (
        ("Email", r"(?:\d{3}\*{4}\d{4}|\w+\*{5}\w+@\w+\.com)"),
        ("LastFourDigits", r"\d{4}"),
    ):
        key = "AccountSwitch" + mode
        options["AccountSwitchMatchMode"]["cases"].append(
            {"name": mode, "option": [key]}
        )
        options[key] = {"type": "input", "inputs": [{"name": mode, "verify": rule}]}
    pi = MaaFWInterface(
        interface_version=2,
        name="example",
        task=[
            {
                "name": "AccountSwitch",
                "entry": "Switch",
                "controller": ["Win32-Front", "ADB"],
                "option": ["AccountSwitchMatchMode"],
            }
        ],
        option=options,
    )
    monkeypatch.setattr(account_switch, "load_interface_model", lambda root: pi)
    return pi


def test_switch_uses_installed_rules(installed_pi):
    options = installed_pi.option
    options["AccountSwitchEmail"].inputs[0].verify = "user-[A-Z]+"
    assert (
        switch_options("user-AB", "ADB", Path())["AccountSwitchEmail"]["values"][
            "Email"
        ]
        == "user-AB"
    )
    with pytest.raises(ValueError):
        switch_options("138****1234", "ADB", Path())
    options["AccountSwitchMatchMode"].cases[0].option.clear()
    with pytest.raises(ValueError):
        switch_options("user-AB", "ADB", Path())
    options["AccountSwitchLastFourDigits"].inputs[0].verify = "["
    with pytest.raises(ValueError, match="校验规则"):
        switch_options("1234", "ADB", Path())


def test_mxu_requires_unique_matching_client(monkeypatch, tmp_path):
    import sys

    win32gui = SimpleNamespace(
        IsWindowVisible=lambda hwnd: True,
        IsIconic=lambda hwnd: False,
        GetClientRect=lambda hwnd: (0, 0, 1280, 720),
    )
    win32process = SimpleNamespace(GetWindowThreadProcessId=lambda hwnd: (1, 1234))
    monkeypatch.setitem(sys.modules, "win32gui", win32gui)
    monkeypatch.setitem(sys.modules, "win32process", win32process)

    target = auto_proxy.ProcessInfo(pid=1234, exe=str(tmp_path / "Endfield.exe"))
    monkeypatch.setattr(auto_proxy, "_pc_client", lambda path: target)
    monkeypatch.setattr(
        auto_proxy,
        "load_interface_model",
        lambda root: SimpleNamespace(controller=[SimpleNamespace(name="Win32-Front")]),
    )
    windows = [SimpleNamespace(hWnd=1)]
    monkeypatch.setattr(
        auto_proxy, "match_controller_windows", lambda controller: windows
    )
    auto_proxy._confirm_pc_window(tmp_path, target)
    windows.append(SimpleNamespace(hWnd=2))
    with pytest.raises(RuntimeError, match="2 个窗口"):
        auto_proxy._confirm_pc_window(tmp_path, target)
    windows.pop()
    monkeypatch.setattr(
        win32process, "GetWindowThreadProcessId", lambda hwnd: (1, 5678)
    )
    with pytest.raises(RuntimeError, match="进程"):
        auto_proxy._confirm_pc_window(tmp_path, target)
