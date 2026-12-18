import type { ConfigValue } from '../../shared/fields'
import type { ResourceOptions } from '../../shared/options'

export type Fields = Record<string, ConfigValue>
export type PlanRow = { slot: string; label: string; keyData: Fields; overrides: Fields; count: number }
export type PlanProps = {
  rows: PlanRow[]
  currentSlot?: string
  resources?: ResourceOptions
  disabled: boolean
  t: (key: string, params?: Record<string, string | number>) => string
}
export type PlanEvents = {
  open: [slot: string]
  editKey: [slot: string, field: string, value: ConfigValue]
  override: [slot: string, patch: Fields | null]
}
export const quickTasks = ['ProtocolSpace', 'AutoEssence', 'AutoCollect', 'SeizeDeliveryJobs']
export const keyFields = ['SanityTaskType', 'AutoEssenceMenu', 'CurrentTask', 'RewardsSetOption'] as const
