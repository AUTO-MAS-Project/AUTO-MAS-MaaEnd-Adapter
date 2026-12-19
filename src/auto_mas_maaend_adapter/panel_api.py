"""MaaEnd 面板需要的上下文及宿主操作。"""

import asyncio
from datetime import datetime
from typing import Annotated
from uuid import UUID

from auto_mas_core import Config, Plugin
from auto_mas_core.host.utils import MAAEND_INVENTORY_TARGET_DEFAULTS, UTC4
from fastapi import APIRouter, Depends, HTTPException, Request

from .api import MaaEndOptionsOut
from .config import MaaEndConfig, MaaEndPlanConfig, MaaEndUserConfig
from .resource_loader import get_loaded_maaend_options

PLUGIN_ID = "maaend_adapter"
router = APIRouter()


def _authorize(request: Request, entry, page: str) -> None:
    if (
        request.headers.get("x-plugin-ui-provider") != PLUGIN_ID
        or request.headers.get("x-plugin-ui-page") != page
    ):
        raise HTTPException(403, "面板与配置类型不匹配")
    mount = Plugin.resolve_frontend_surfaces(entry).get(page)
    if mount is None or mount.activationId != request.headers.get(
        "x-plugin-ui-activation"
    ):
        raise HTTPException(409, "插件界面已失效，请重新打开")


def _script(script_id: UUID) -> MaaEndConfig:
    script = Config.ScriptConfig.get(script_id)
    if not isinstance(script, MaaEndConfig):
        raise HTTPException(404, "找不到 MaaEnd 托管")
    return script


async def _script_panel(request: Request, script_id: UUID) -> MaaEndConfig:
    script = _script(script_id)
    _authorize(request, script, "script")
    return script


async def _user_panel(
    request: Request, script_id: UUID, user_id: UUID
) -> MaaEndUserConfig:
    user = _script(script_id).users.get(user_id)
    if not isinstance(user, MaaEndUserConfig):
        raise HTTPException(404, "找不到 MaaEnd 账号")
    _authorize(request, user, "user")
    return user


async def _plan_panel(request: Request, plan_id: UUID) -> MaaEndPlanConfig:
    plan = Config.PlanConfig.get(plan_id)
    if not isinstance(plan, MaaEndPlanConfig):
        raise HTTPException(404, "找不到 MaaEnd 计划表")
    _authorize(request, plan, "plan")
    return plan


ScriptPanel = Annotated[MaaEndConfig, Depends(_script_panel)]
UserPanel = Annotated[MaaEndUserConfig, Depends(_user_panel)]
PlanPanel = Annotated[MaaEndPlanConfig, Depends(_plan_panel)]


@router.get("/editor/script/{script_id}")
async def script_context(script: ScriptPanel):
    return {"path": script.Info.Path}


@router.get("/editor/user/{script_id}/{user_id}")
async def user_context(script_id: UUID, user: UserPanel):
    script = _script(script_id)
    return {
        "path": script.Info.Path,
        "controller": script.Game.ControllerType,
        "base": user.info.mode,
        "quickConfig": user.info.if_quick_config,
        "sanityStrategy": user.info.sanity_strategy,
        "sanityMode": user.info.sanity_mode,
        "essenceMode": user.info.auto_essence_mode,
        "inventoryDefaults": MAAEND_INVENTORY_TARGET_DEFAULTS,
        # 草稿切换计划时不回写账号，只预取各 MaaEnd 计划当天的任务供面板预览。
        "plans": {
            str(uid): {"name": plan.Info.Name, "key": plan.get_current_key()}
            for uid, plan in Config.PlanConfig.items()
            if isinstance(plan, MaaEndPlanConfig)
        },
    }


@router.get("/editor/plan/{plan_id}")
async def plan_context(plan: PlanPanel):
    return {
        "mode": plan.Info.Mode,
        "rotateDays": plan.Info.RotateDays,
        "currentSlot": plan.current_group(datetime.now(tz=UTC4)),
        "inventoryDefaults": MAAEND_INVENTORY_TARGET_DEFAULTS,
    }


@router.get("/editor/plan/{plan_id}/options")
async def plan_options(_plan: PlanPanel) -> MaaEndOptionsOut:
    paths = dict.fromkeys(
        script.Info.Path
        for script in Config.ScriptConfig.values()
        if isinstance(script, MaaEndConfig) and script.Info.Path is not None
    )
    resources = await asyncio.gather(
        *(asyncio.to_thread(get_loaded_maaend_options, path) for path in paths),
        return_exceptions=True,
    )
    choices = {
        name: {} for name in ("crisisDrills", "essenceLocations", "essenceMenus")
    }
    groups = {"essenceTargetWeaponGroups": {}, "autoCollectGroups": {}}
    inventory = None
    inventory_choices = {"inputs": {}, "claimModes": {}}
    failures = []
    for resource in resources:
        if isinstance(resource, Exception):
            failures.append(str(resource))
            continue
        for name, values in choices.items():
            for item in resource[name]:
                values.setdefault(item["value"], item)
        for name, merged in groups.items():
            for group in resource[name]:
                entry = merged.setdefault(group["value"], {**group, "options": {}})
                for item in group["options"]:
                    entry["options"].setdefault(item["value"], item)
                if name == "autoCollectGroups":
                    entry["defaultCases"] = list(
                        dict.fromkeys(entry["defaultCases"] + group["defaultCases"])
                    )
        if source := resource["inventory"]:
            if inventory is None:
                inventory = {"description": source["description"]}
            for name, values in inventory_choices.items():
                for item in source[name]:
                    values.setdefault(item["value"], item)
    if failures and len(failures) == len(resources):
        raise HTTPException(422, failures[0])
    if inventory is not None:
        for name, values in inventory_choices.items():
            inventory[name] = list(values.values())
    for merged in groups.values():
        for entry in merged.values():
            entry["options"] = list(entry["options"].values())
    return MaaEndOptionsOut(
        controllers=[],
        controllerTypes={},
        inventory=inventory,
        **{name: list(values.values()) for name, values in groups.items()},
        **{name: list(values.values()) for name, values in choices.items()},
    )
