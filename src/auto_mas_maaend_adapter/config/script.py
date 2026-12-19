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

"""MaaEnd 托管配置，保留原字段名并暴露插件用户集合。"""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path as NativePath
from typing import Annotated, Any, ClassVar, Literal

from auto_mas_core import Plugin, ScriptEntry, ui
from auto_mas_core.host.config import (
    ConfigCollection,
    ConfigGroup,
    ExportContext,
    NodeState,
    Trigger,
    UiVisibility,
    Virtual,
    collection,
    encrypted,
    trigger,
    trigger_field,
    ui_visibility,
    virtual_field,
)
from auto_mas_core.host.config_hints import LegacyMarker
from auto_mas_core.host.config_types import (
    STANDARD_BLOCKED_DIRS,
    FolderPath,
    path_policy,
)
from auto_mas_core.host.models_config_shared import none_as
from pydantic import (
    Field,
    SerializationInfo,
    SerializerFunctionWrapHandler,
    model_serializer,
)

from .binding import ScriptTarget
from .user import MaaEndUserConfig

MaaEndInstallPath = Annotated[
    NativePath | None, path_policy(kind="folder", blocked_dirs=STANDARD_BLOCKED_DIRS)
]
"""保留更新中断时暂缺的安装路径，供恢复入口定位相邻的原安装备份。"""


class MaaEndConfig(ScriptEntry):
    game: Annotated[
        ScriptTarget, ui(visibility=lambda entry: entry._game_visibility())
    ] = Field(default_factory=ScriptTarget)

    def _game_visibility(self) -> UiVisibility:
        from .binding import ANDROID, PC

        return (
            UiVisibility.SHOW
            if self.Game.ControllerType in (PC, *ANDROID)
            else UiVisibility.HIDE
        )

    @virtual_field("game.expect")
    def _get_game_expect(self):
        from .binding import expectation

        return expectation(self, self.game)

    @virtual_field("ui.hints")
    def _get_ui_hints(self):
        from .binding import filter_games

        return filter_games(super()._get_ui_hints(), self)

    related_config: ClassVar = {}

    class Action(ConfigGroup):
        import_native: Trigger = trigger(timeout=300, description="导入原生配置")

    action: Action = Field(default_factory=Action)

    @ui_visibility("action.import_native")
    def _import_native_visibility(self) -> UiVisibility:
        return UiVisibility.SHOW if self.Info.Path else UiVisibility.HIDE

    @trigger_field("action.import_native", finish_on_cancel=True)
    async def import_native(self) -> None:
        from ..config_service import import_native_config

        await import_native_config(self)

    class GameFields(ConfigGroup):
        CloseOnFinish: bool = Field(
            default_factory=lambda: True, description="结束后是否关闭游戏"
        )

        ControllerType: str = Field(
            default_factory=lambda: "", description="控制器类型"
        )

        AutoHDR: Literal["Unchanged", "Disable", "Enable"] = Field(
            default_factory=lambda: "Unchanged",
            description="MaaEnd 启动时的自动 HDR 设置",
        )

        SetResolution: bool = Field(
            default_factory=lambda: False,
            description="是否在启动游戏时执行 MaaEnd 分辨率设置预任务",
        )

        WaitTime: Annotated[int, Field(ge=60, le=9999), none_as(60)] = Field(
            default_factory=lambda: 60, description="等待时间（秒）"
        )

    Game: GameFields = Field(default_factory=GameFields)

    class InfoFields(ConfigGroup):
        Name: str = Field(
            default_factory=lambda: "新 MaaEnd 托管", description="MaaEnd 托管名称"
        )

        # 目录切换中断时路径可能暂时不存在，必须保留以便运行前恢复原安装。
        Path: MaaEndInstallPath = Field(
            default_factory=lambda: None, description="MaaEnd 路径"
        )

    Info: InfoFields = Field(default_factory=InfoFields)

    class RunFields(ConfigGroup):
        HardTimeLimit: Annotated[int, Field(ge=1, le=9999), none_as(1)] = Field(
            default_factory=lambda: 120,
            description="单账号运行总时限（分钟），包含等待和全部重试",
        )

        IfSaveLogBundle: bool = Field(
            default_factory=lambda: False,
            description="任务失败时是否按 MaaEnd 的导出规则打包运行日志",
        )

        LogBundlePath: FolderPath = Field(
            default_factory=lambda: None,
            description="任务失败时保存日志包的目录，留空使用 MAS 目录下的 debug/maaend",
        )

        ProxyTimesLimit: Annotated[int, Field(ge=0, le=9999), none_as(0)] = Field(
            default_factory=lambda: 0, description="每日代理次数限制"
        )

        RunTimeLimit: Annotated[int, Field(ge=1, le=9999), none_as(1)] = Field(
            default_factory=lambda: 10, description="运行超时阈值"
        )

        RunTimesLimit: Annotated[int, Field(ge=1, le=9999), none_as(1)] = Field(
            default_factory=lambda: 3, description="运行次数限制"
        )

        TaskTransitionMethod: Literal["NoAction", "ExitGame"] = Field(
            default_factory=lambda: "NoAction", description="任务切换方式"
        )

        failure_replay_enabled: Annotated[bool, ui(span=8)] = Field(
            default=False, description="OBS 失败回放"
        )

    Run: RunFields = Field(default_factory=RunFields)

    @ui_visibility("Run.failure_replay_enabled")
    def _failure_replay_visibility(self) -> UiVisibility:
        return (
            UiVisibility.SHOW
            if Plugin.services.get("obs.save_replay") is not None
            else UiVisibility.HIDE
        )

    class UpdateFields(ConfigGroup):
        TakeoverEnabled: bool = Field(
            default_factory=lambda: False,
            description="运行前由 MAS 下载、校验并安装 MaaEnd 官方完整包；不暂停 MXU 自身的更新检查",
        )
        PackageMode: Literal["full", "incremental"] = Field(
            default="full",
            description="全量或优先增量；增量有风险，无可信缓存、匹配增量包或校验失败时回退全量",
        )
        Channel: Literal["stable", "beta"] = Field(
            default_factory=lambda: "stable", description="MaaEnd 更新通道"
        )
        MirrorChyanCDK: Annotated[str, encrypted()] = Field(
            default_factory=lambda: "",
            description="MaaEnd Mirror 酱 CDK，留空使用全局 CDK，无 CDK 使用 GitHub",
        )

    Update: UpdateFields = Field(default_factory=UpdateFields)

    @classmethod
    def normalize_payload(cls, data):
        data = deepcopy(data)
        if "UserData" in data:
            data["users"] = data.pop("UserData")
        sub = data.get("SubConfigsInfo")
        if isinstance(sub, dict) and "UserData" in sub:
            sub["users"] = sub.pop("UserData")
        run_data = data.get("Run")
        if isinstance(run_data, dict):
            # 旧字段可能为降级保留；是否进入分身由宿主按当前 Targets 迁移。
            run_data.pop("ExecutionSession", None)
        return data

    async def _activate_from_payload(self, payload, *, regenerate_uuids=False):
        await super()._activate_from_payload(
            type(self).normalize_payload(payload), regenerate_uuids=regenerate_uuids
        )

    @model_serializer(mode="wrap")
    def _serialize(
        self,
        handler: SerializerFunctionWrapHandler,
        info: SerializationInfo,
    ) -> dict[str, Any]:
        """稳定配置沿用内置版的账号集合键，便于旧版直接读取。"""
        document = super()._serialize(handler, info)
        if (
            info.mode == "json"
            and ExportContext.from_dump(info.context).audience in ("persist", "export")
            # JSON 升级用冷态模型导出字段，再按声明的键补入账号集合。
            and self.activation_state == NodeState.ACTIVE
            and "users" in document
        ):
            document["UserData"] = document.pop("users")
            # 内置版仍从 UserData 下的旧字段读取。只转换磁盘和导出副本，
            # 不在运行模型或 API 上维护两套值。
            for user in document["UserData"]["data"].values():
                for group, model, old_group in (
                    ("info", MaaEndUserConfig.InfoFields, "Info"),
                    ("notify", MaaEndUserConfig.NotifyFields, "Notify"),
                ):
                    values = user.get(group, {})
                    for name, field in model.model_fields.items():
                        if name not in values:
                            continue
                        for marker in field.metadata:
                            if (
                                isinstance(marker, LegacyMarker)
                                and marker.group == old_group
                                and marker.convert is None
                            ):
                                user.setdefault(old_group, {})[marker.name] = (
                                    values.pop(name)
                                )
                                break
                    if not values:
                        user.pop(group, None)
                if "custom_webhooks" in user:
                    user["Notify_CustomWebhooks"] = user.pop("custom_webhooks")
        return document

    users: ConfigCollection[MaaEndUserConfig] = collection(MaaEndUserConfig)

    class Metadata(ScriptEntry.Info):
        name: Virtual[str] = None  # pyright: ignore[reportIncompatibleVariableOverride]

    info: Metadata = Field(default_factory=Metadata)  # pyright: ignore[reportIncompatibleVariableOverride]

    @virtual_field("info.name")
    def plugin_name(self):
        return self.Info.Name
