/**
 * 计划表 `Key` 载荷的写入归一化。
 *
 * `Key` 是**互斥的两族**字段：基质族只有 `AutoEssence*`，协议空间族只有
 * `Operator/Weapon/CrisisDrills`。后端按 `SanityTaskType` 做 `Literal` 校验，
 * 把另一族的残留字段一起提交会整条被拒。所以每次写入都必须重建整个载荷，
 * 只保留当前任务类型那一族的字段。
 *
 * 奖励组也在这里归位：只有 `rewardTasks` 里的具体任务支持 A/B 组，
 * 否则残留的 B 组会让后端拒收（或让界面显示一个不生效的选择）。
 */
import type { ConfigValue } from './bridge'
import { rewardTasks } from './options'

/** 每个任务类型在载荷里的默认具体任务。 */
const DEFAULT_TASK: Record<string, string> = {
  OperatorProgression: 'OperatorEXP',
  WeaponProgression: 'WeaponEXP',
  CrisisDrills: 'AdvancedProgression1',
}

/** 合并改动并按当前任务类型重建 `Key`，只保留该族的字段。 */
export function buildPlanKey(
  current: Record<string, ConfigValue>,
  patch: Record<string, ConfigValue>
): Record<string, ConfigValue> {
  const next: Record<string, ConfigValue> = { ...current, ...patch }
  const type = String(next.SanityTaskType ?? 'OperatorProgression')

  if (type === 'Essence') {
    const weapons = Array.isArray(next.AutoEssenceTargetWeapons)
      ? (next.AutoEssenceTargetWeapons as string[])
      : []
    return {
      SanityTaskType: 'Essence',
      // 旧载荷可能没有 Menu：按是否已有目标武器反推，与运行时的判断一致。
      AutoEssenceMenu: String(next.AutoEssenceMenu ?? (weapons.length ? 'Target' : 'Location')),
      AutoEssenceSpecifiedLocation: String(next.AutoEssenceSpecifiedLocation ?? ''),
      AutoEssenceTargetWeapons: weapons,
    }
  }

  const task = String(next[type] ?? DEFAULT_TASK[type] ?? '')
  return {
    SanityTaskType: type,
    OperatorProgression: String(next.OperatorProgression ?? 'OperatorEXP'),
    WeaponProgression: String(next.WeaponProgression ?? 'WeaponEXP'),
    CrisisDrills: String(next.CrisisDrills ?? 'AdvancedProgression1'),
    RewardsSetOption: rewardTasks.has(task)
      ? String(next.RewardsSetOption ?? 'RewardsSetA')
      : 'RewardsSetA',
  }
}
