"""从已登记的游戏目标收窄本专项可使用的控制器。"""

from auto_mas_core import AccountGameBinding, GameBinding, config_manager
from auto_mas_core.host.config import NodeState
from auto_mas_core.host.core import GameManager
from maafw_interface.host.device_state import bound_game
from pydantic import ValidationInfo, field_validator

PC = "Win32-Front"
ANDROID = {"ADB", "CloudADB"}


def compatible(controller, game):
    if game is None:
        return False
    if controller == PC:
        return (
            GameManager.game_type_key(game) == "hypergryph_launcher"
            and game.info.type == "client"
            and game.info.channel == "CN"
        )
    return (
        controller in ANDROID
        and game.info.type == "emulator"
        and GameManager.game_type_key(game) != "avd"
    )


def validate_device(script, account, device):
    """按已锁定的两级配置核实本轮授权，失效绑定不能退回原生。"""
    entry = bound_game(script, account, device)
    if entry is None:
        return
    controller = script.Game.ControllerType
    if not compatible(controller, entry):
        raise ValueError("所选设备与 MaaEnd 控制器不匹配")
    if controller == PC and account.info.server not in ("CN", "官服"):
        raise ValueError("鹰角启动器设备仅支持国服官服")


def allowed(script, value):
    if value == "-":
        return True
    uid = script.game.game_id if value == "@parent" else value
    if uid == "-":
        return False
    game = config_manager.get_collection("games").get(uid)
    return compatible(script.Game.ControllerType, game)


def _check_target(value, info: ValidationInfo):
    # 旧数据加载时保留原选择，避免错误绑定被当成原生启动。
    entry = (info.context or {}).get("entry")
    if entry is not None and entry.activation_state == NodeState.ACTIVE:
        script = (
            entry.parent.parent if isinstance(entry.game, AccountGameBinding) else entry
        )
        if not allowed(script, value):
            raise ValueError("所选游戏设备与 MaaEnd 控制器不匹配，请重新选择")
    return value


class ScriptTarget(GameBinding):
    _check_game = field_validator("game_id")(_check_target)


class AccountTarget(AccountGameBinding):
    _check_game = field_validator("game_id")(_check_target)


def filter_games(hints, script):
    if not script:
        return hints
    for hint in hints.get("game", ()):
        if hint["field"] != "game_id":
            continue
        hint["options"] = [
            option
            for option in hint.get("options", ())
            if allowed(script, option["value"])
        ]
    return hints


def expectation(script, binding):
    if (
        script is None
        or binding.game_id in ("-", "@parent")
        or script.Game.ControllerType != PC
    ):
        return None
    settings = script.Game
    expect = {}
    if settings.SetResolution:
        expect["resolution"] = {"mode": "Window", "width": 1280, "height": 720}
    if settings.AutoHDR != "Unchanged":
        expect["auto_hdr"] = settings.AutoHDR
    return expect or None
