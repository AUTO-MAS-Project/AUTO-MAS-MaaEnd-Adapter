/**
 * 面板接口的返回形状：与 `panel_api.py` 的路由一一对应。
 */

import type { ConfigValue } from './fields'

/** `GET /editor/script/{id}`：安装目录与已绑定的客户端 / 启动器。 */
export type ScriptContext = {
  path: string | null
  executable: string | null
  launcher: string | null
}

/** `GET /editor/script/{id}/update`：手动检查更新的任务状态。 */
export type UpdateState = {
  taskId: string
  status: 'pending' | 'running' | 'success' | 'error' | 'cancelled'
  log: string
}

/** 启动器来源：自动识别（只读展示）或手动指定（写回游戏绑定）。 */
export type LauncherSource = 'auto' | 'manual'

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
