export const INVENTORY_TARGET_MAX = '3000000000'

export function isInventoryTargetValid(value: string): boolean {
  return value.match(/^(0|[1-9][0-9]{0,8}|[12][0-9]{9}|3000000000)$/)?.[0] === value
}

/**
 * 读库存目标覆写表（`Task.SupplyPlanLimits` 的 JSON 字符串）。
 *
 * 返回 `null` 表示载荷不可用（非法 JSON、非对象、某项数量不合规）；
 * 调用方据此提示用户修复，而不是当成空表——空表会在下次保存时清掉全部目标。
 */
export function readInventoryTargets(raw: string | null | undefined): Record<string, string> | null {
  if (typeof raw !== 'string' || raw === '') return null
  let parsed: unknown
  try {
    parsed = JSON.parse(raw)
  } catch {
    return null
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return null
  const entries = Object.entries(parsed)
  if (
    entries.some(([, quantity]) => typeof quantity !== 'string' || !isInventoryTargetValid(quantity))
  ) {
    return null
  }
  return Object.fromEntries(entries) as Record<string, string>
}

export function isInventoryTargetActive(value: string | undefined): boolean {
  return !!value && isInventoryTargetValid(value) && value !== '0'
}
