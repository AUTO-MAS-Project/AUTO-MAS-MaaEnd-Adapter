/**
 * 计划表的时段键：`ALL` / 星期名 / `DayN`。
 *
 * 计划表把每个时段存成一个配置分组（`ALL`、`Monday`、`Day1`…），所以「哪些列要显示」
 * 「这一格能不能改」「表头怎么写」都由当前模式决定。这三件事集中在这里，
 * 表格组件只负责把它们画出来。
 *
 * 规则与 `MaaEndPlanConfig.current_group` 一致：
 * - `ALL` 模式只用 `ALL` 分组，其余时段不可编辑；
 * - `Weekly` 用星期名；
 * - `Rotate` 用 `Day1`…`DayN`（N 来自 `Info.RotateDays`）。
 */
import type { PlanContext } from './types'
import { weekdays } from './options'

/** 当前模式下存在数据的天键（不含 `ALL`）。 */
export function daySlots(context: PlanContext | undefined): string[] {
  if (context?.mode === 'Weekly') return [...weekdays]
  if (context?.mode === 'Rotate') {
    const days = context.rotateDays ?? 0
    return Array.from({ length: days }, (_, index) => `Day${index + 1}`)
  }
  return []
}

/**
 * 表格的时段列。
 *
 * 配置视图总是带 `ALL`（统一配置的落点）；简洁视图在有天键时只列天键，
 * 避免把「统一配置」混进逐日列表。
 */
export function slotColumns(context: PlanContext | undefined, simple: boolean): string[] {
  const days = daySlots(context)
  return simple && days.length ? days : ['ALL', ...days]
}

/**
 * 该时段是否可编辑。
 *
 * 统一配置模式下只有 `ALL` 生效；周计划 / 轮换模式下 `ALL` 不生效——两种模式的
 * 生效分组互斥，改错了不会被执行，所以直接禁用。
 */
export function slotEditable(context: PlanContext | undefined, slot: string): boolean {
  return context?.mode === 'ALL' ? slot === 'ALL' : slot !== 'ALL'
}

/**
 * 时段表头。
 *
 * `DayN` 走带参数的 `dayN` 键（各语言的序数写法不同，不能靠拼接）；
 * 其余键（`ALL` 与星期名）直接在词表里。
 */
export function slotLabel(
  slot: string,
  t: (key: string, params?: Record<string, string | number>) => string
): string {
  if (slot.startsWith('Day')) return t('dayN', { n: slot.slice(3) })
  return t(slot)
}
