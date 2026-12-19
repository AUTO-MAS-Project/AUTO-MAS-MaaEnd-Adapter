/**
 * 面板接口的返回形状：与 `panel_api.py` 的路由一一对应。
 */

import type { ConfigValue } from './fields'

/** `GET /editor/script/{id}`：安装目录。 */
export type ScriptContext = {
  path: string | null
}


/** `GET /editor/user/{script}/{user}`：账号页的上下文。 */
export type UserContext = {
  path: string | null
  controller: string
  base: 'shared' | 'independent' | 'native'
  quickConfig: boolean
  sanityStrategy: 'MAS' | 'Native' | 'Inventory'
  sanityMode: string
  essenceMode: string
  plans: Record<string, { name: string; key: Record<string, ConfigValue> }>
  inventoryDefaults: Record<string, string>
}

/** `GET /editor/plan/{id}`：计划表的模式与轮换天数。 */
export type PlanContext = {
  mode: 'ALL' | 'Weekly' | 'Rotate'
  rotateDays: number
  currentSlot?: string
  inventoryDefaults?: Record<string, string>
}
