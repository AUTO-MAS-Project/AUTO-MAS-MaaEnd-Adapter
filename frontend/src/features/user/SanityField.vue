<script setup lang="ts">
import { computed } from 'vue'
import ConfigField from '../script/ConfigField.vue'
import type { ConfigValue } from '../../shared/bridge'
import {
  choices,
  protocolTasks,
  protocolTypes,
  rewardOptions,
  rewardTasks,
  type Option,
  type ResourceOptions,
} from '../../shared/options'

/**
 * 理智任务联动控件：任务类型 → 具体任务 → 奖励组。
 *
 * 对齐 v5.10.0-beta.1 `MaaEndPlanTable` / `MaaEndSanitySection` 的联动规则：
 * - 任务类型决定「具体任务」的可选项（干员 / 武器 / 危境预演 / 基质）；
 * - 基质按模式切换成地点或目标武器，目标武器缺目录项时补一组「已保存的选项」；
 * - 奖励组只在当前具体任务支持 A/B 组时可选。
 *
 * 已保存但目录里已不存在的值必须原样展示（后端仍认这个值），
 * 因此所有下拉都会把未知旧值补成一个选项，而不是显示空白。
 */
const props = defineProps<{
  field: 'SanityTaskType' | 'AutoEssenceMenu' | 'CurrentTask' | 'RewardsSetOption'
  value: Record<string, ConfigValue>
  resources?: ResourceOptions
  mode?: 'protocol' | 'essence'
  t: (key: string) => string
  disabled?: boolean
  compact?: boolean
  readOnly?: boolean
}>()
const emit = defineEmits<{ change: [field: string, value: ConfigValue] }>()

const type = computed(() => {
  if (props.mode === 'essence') return 'Essence'
  const saved = String(props.value.SanityTaskType ?? 'OperatorProgression')
  return props.mode === 'protocol' && saved === 'Essence' ? 'OperatorProgression' : saved
})
const weapons = computed(() => (props.value.AutoEssenceTargetWeapons as string[] | undefined) ?? [])
const menu = computed(() =>
  String(props.value.AutoEssenceMenu ?? (weapons.value.length ? 'Target' : 'Location'))
)
const taskTypes = computed(() => {
  const saved = String(props.value.SanityTaskType ?? '')
  const known = [...protocolTypes, 'Essence']
  const available = [
    ...protocolTypes,
    ...(!props.mode &&
    (props.resources?.essenceLocations.length || props.resources?.essenceTargetWeaponGroups.length)
      ? ['Essence']
      : []),
  ]
  // 目录缺项时仍要能显示并保存旧值。
  return saved && !known.includes(saved) ? [...available, saved] : available
})
const taskField = computed(() => {
  if (type.value !== 'Essence') return type.value
  return menu.value === 'Target' ? 'AutoEssenceTargetWeapons' : 'AutoEssenceSpecifiedLocation'
})
const currentTask = computed(() =>
  props.value[taskField.value] ??
  (type.value === 'CrisisDrills' ? 'AdvancedProgression1' : protocolTasks[type.value]?.[0])
)
const taskOptions = computed<Option[]>(() => {
  if (type.value === 'Essence') {
    if (menu.value === 'Target') return []
    return withSaved(props.resources?.essenceLocations ?? [], String(currentTask.value ?? ''))
  }
  if (type.value === 'CrisisDrills') {
    return withSaved(props.resources?.crisisDrills ?? [], String(currentTask.value ?? ''))
  }
  return choices(protocolTasks[type.value] ?? [], props.t)
})
const weaponGroups = computed(() => {
  const groups = props.resources?.essenceTargetWeaponGroups ?? []
  const known = new Set(groups.flatMap(group => group.options.map(option => option.value)))
  const saved = weapons.value.filter(value => !known.has(value))
  return saved.length
    ? [
        ...groups,
        { value: 'saved', label: props.t('savedOptions'), options: choices(saved, value => value) },
      ]
    : groups
})
const hasRewards = computed(() => rewardTasks.has(String(currentTask.value)))
const taskApplicable = computed(() => type.value !== 'Essence' || menu.value !== 'Random')
const menuApplicable = computed(() => type.value === 'Essence')
const menuOptions = computed(() =>
  props.resources?.essenceMenus.length ? props.resources.essenceMenus : choices(['Location'], props.t)
)
const optionLabel = (options: Option[], value: string) =>
  options.find(option => option.value === value)?.label ?? value
const summary = computed(() => {
  switch (props.field) {
    case 'SanityTaskType':
      return props.t(type.value)
    case 'AutoEssenceMenu':
      return optionLabel(menuOptions.value, menu.value)
    case 'CurrentTask':
      if (!taskApplicable.value) return
      if (menuApplicable.value && menu.value === 'Target') {
        const options = weaponGroups.value.flatMap(group => group.options)
        return weapons.value.map(value => optionLabel(options, value)).join('、')
      }
      return optionLabel(taskOptions.value, String(currentTask.value ?? ''))
    case 'RewardsSetOption':
      if (hasRewards.value) return props.t(String(props.value.RewardsSetOption ?? 'RewardsSetA'))
  }
})

/** 旧值不在目录里时补一项，保证下拉显示的是落盘值而不是占位符。 */
function withSaved(options: Option[], saved: string): Option[] {
  if (!saved || options.some(option => option.value === saved)) return options
  return [{ label: saved, value: saved }, ...options]
}
</script>

<template>
  <template v-if="readOnly">
    <a-form-item v-if="summary !== undefined" :label="t(field === 'CurrentTask' ? taskField : field)">
      <div class="plan-mode-display">{{ summary || '—' }}</div>
    </a-form-item>
  </template>
  <ConfigField
    v-else-if="field === 'SanityTaskType'"
    :label="t(field)"
    :value="type"
    :options="choices(taskTypes, t)"
    :disabled="disabled"
    :compact="compact"
    @change="emit('change', field, $event)"
  />
  <ConfigField
    v-else-if="field === 'AutoEssenceMenu' && (menuApplicable || compact)"
    :label="t(field)"
    :value="menu"
    :options="menuOptions"
    :disabled="disabled || !menuApplicable"
    :compact="compact"
    @change="emit('change', field, $event)"
  />
  <template v-else-if="field === 'CurrentTask'">
    <ConfigField
      v-if="type === 'Essence' && menu === 'Target'"
      :label="t(taskField)"
      :value="weapons"
      :groups="weaponGroups"
      :disabled="disabled || !resources"
      :compact="compact"
      @change="emit('change', taskField, $event)"
    />
    <ConfigField
      v-else-if="taskApplicable || compact"
      :label="t(taskField)"
      :value="currentTask || null"
      :options="taskOptions"
      :placeholder="t('select')"
      :disabled="disabled || !taskApplicable || !taskOptions.length"
      :compact="compact"
      @change="emit('change', taskField, $event)"
    />
  </template>
  <ConfigField
    v-else-if="field === 'RewardsSetOption' && (hasRewards || compact)"
    :label="t(field)"
    :value="value.RewardsSetOption ?? 'RewardsSetA'"
    :options="choices(rewardOptions, t)"
    :disabled="disabled || !hasRewards"
    :compact="compact"
    @change="emit('change', field, $event)"
  />
</template>

<style scoped>
.plan-mode-display {
  min-height: 32px;
  display: flex;
  align-items: center;
  color: var(--ant-color-text-secondary);
}
</style>
