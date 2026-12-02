/**
 * 手动检查更新的状态呈现。
 *
 * 更新任务的状态来自宿主任务系统（`pending` / `running` / `success` / `error` /
 * `cancelled`）。「是否还在跑」决定是否继续轮询、是否允许关闭弹窗；色调决定状态
 * 胶囊的颜色。两件事集中在这里，弹窗与轮询共用同一判断。
 */
import type { UpdateState } from './types'

export type UpdateTone = 'processing' | 'success' | 'error' | 'warning' | 'neutral'

/** 状态胶囊色调：进行中走主色，失败走危险色，中止走警告色。 */
export function updateTone(status: UpdateState['status'] | undefined): UpdateTone {
  switch (status) {
    case 'pending':
    case 'running':
      return 'processing'
    case 'success':
      return 'success'
    case 'error':
      return 'error'
    case 'cancelled':
      return 'warning'
    default:
      return 'neutral'
  }
}

/** 任务是否仍在进行。 */
export function updateRunning(status: UpdateState['status'] | undefined): boolean {
  return status === 'pending' || status === 'running'
}
