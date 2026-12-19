import type { PluginPanelConfig } from '@auto-mas/host'
import { taskGroups } from '../../shared/options'

// 多选项只比较内容，不改变草稿中的顺序。
function selection(value: unknown) {
  return Array.isArray(value) ? [...value].sort() : value
}

function jsonField(raw: unknown) {
  if (typeof raw !== 'string') return raw
  try {
    const value = JSON.parse(raw)
    if (Array.isArray(value)) return selection(value)
    if (value && typeof value === 'object') {
      return Object.fromEntries(Object.keys(value).sort().map(key => [key, value[key]]))
    }
  } catch {
    // 损坏的载荷保留原文，交给原表单提示和修复。
  }
  return raw
}

export function taskTabSnapshots(config: PluginPanelConfig): Record<string, string> {
  const task = config.Task ?? {}
  const info = config.info ?? {}
  const switches = (names: string[]) => JSON.stringify(names.map(name => task[`If${name}`]))
  return {
    ProtocolSpace: JSON.stringify([
      task.IfProtocolSpace, info.sanity_strategy, info.sanity_mode,
      task.SanityTaskType, task.OperatorProgression, task.WeaponProgression, task.CrisisDrills,
      task.RewardsSetOption, task.ProtocolSpaceObtainModeClaim, task.IfAutoUseSpMedication,
      jsonField(task.SupplyPlanLimits),
    ]),
    AutoEssence: JSON.stringify([
      task.IfAutoEssence, info.auto_essence_mode, task.AutoEssenceMenu,
      task.AutoEssenceSpecifiedLocation, selection(task.AutoEssenceTargetWeapons),
    ]),
    Infrastructure: switches(taskGroups.Infrastructure),
    Daily: switches(taskGroups.Daily),
    AutoCollect: JSON.stringify([
      task.IfAutoCollect, task.AutoCollectMode,
      selection(task.AutoCollectRoutes), selection(task.AutoCollectCommonRoutes),
    ]),
    SeizeDeliveryJobs: JSON.stringify([
      task.IfSeizeDeliveryJobs, task.SeizeDeliveryJobsReward, task.SeizeDeliveryJobsCommissionSource,
    ]),
    dailyLimits: JSON.stringify(jsonField(task.DailyOnceTasks)),
  }
}
