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
