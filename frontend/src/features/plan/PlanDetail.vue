<script setup lang="ts">
import { computed, onScopeDispose, ref, watch } from 'vue'
import { ArrowLeftOutlined, UndoOutlined } from '@ant-design/icons-vue'
import type { PluginPanelContext } from '@auto-mas/host'
import { choices, taskGroups } from '../../shared/options'
import type { ConfigValue } from '../../shared/fields'
import CollectRoutes from '../user/CollectRoutes.vue'
import InventoryFields from '../user/InventoryFields.vue'
import SanityField from '../user/SanityField.vue'
import OverrideField from './OverrideField.vue'
import { keyFields, quickTasks, type PlanEvents, type PlanProps, type PlanRow } from './plan'

const props = defineProps<PlanProps & {
  panel: PluginPanelContext
  row: PlanRow
  defaults: Record<string, string>
  remembered: Map<string, string>
}>()
const emit = defineEmits<PlanEvents>()
const active = ref('ProtocolSpace')
const data = computed(() => props.row.overrides)
const rewardDraft = ref<number | null>()
const invalidReward = computed(() => {
  const value = rewardDraft.value
  return value !== undefined && (value === null || !Number.isFinite(value) || value < 0 || value > 9999)
})
watch([() => props.row.slot, () => data.value.SeizeDeliveryJobsReward, props.panel.configRevision], () => {
  rewardDraft.value = undefined
})
function flushReward(): boolean {
  if (invalidReward.value) return false
  const value = rewardDraft.value
  if (value !== undefined && value !== data.value.SeizeDeliveryJobsReward) {
    save('SeizeDeliveryJobsReward', value)
  }
  rewardDraft.value = undefined
  return true
}
const stopRewardGuard = props.panel.registerBeforeLeave?.(flushReward, { checkpoint: true })
onScopeDispose(() => stopRewardGuard?.())

const inventoryField = ref<InstanceType<typeof InventoryFields>>()
const editor = ref<HTMLElement>()
function canNavigate() {
  if (!inventoryField.value?.hasInvalid && flushReward()) return true
  editor.value?.querySelector<HTMLInputElement>('input[aria-invalid="true"], .ant-input-number-status-error input')?.focus()
  return false
}
function switchTab(key: string) {
  if (canNavigate()) active.value = key
}
function navigate(slot: string) {
  if (canNavigate()) emit('open', slot)
}
function clearOverrides() {
  rewardDraft.value = undefined
  emit('override', props.row.slot, null)
}

const sanity = ['ProtocolSpace', 'AutoEssence']
const navigation = [
  { title: 'sanityGroup', items: sanity },
  { title: 'routineGroup', items: [...Object.keys(taskGroups), 'AutoCollect', 'SeizeDeliveryJobs'] },
  { title: 'executionRules', items: ['dailyLimits'] },
]
const dailyGroups = { ...taskGroups, sanityGroup: sanity }
const group = computed(() => taskGroups[active.value as keyof typeof taskGroups])
const routeKeys = ['AutoCollectRoutes', 'AutoCollectCommonRoutes']
const fields: Record<string, string[]> = {
  ProtocolSpace: ['IfProtocolSpace', 'sanity_strategy', 'ProtocolSpaceObtainModeClaim', 'IfAutoUseSpMedication', 'SupplyPlanLimits'],
  AutoEssence: ['IfAutoEssence'],
  Infrastructure: taskGroups.Infrastructure.map(name => 'If' + name),
  Daily: taskGroups.Daily.map(name => 'If' + name),
  AutoCollect: ['IfAutoCollect', 'AutoCollectMode', ...routeKeys],
  SeizeDeliveryJobs: ['IfSeizeDeliveryJobs', 'SeizeDeliveryJobsReward', 'SeizeDeliveryJobsCommissionSource'],
  dailyLimits: ['DailyOnceTasks'],
}
function count(key: string) {
  return fields[key].filter(field => data.value[field] != null).length
}
function save(field: string, value: ConfigValue) {
  emit('override', props.row.slot, { [field]: value })
}
function setGroup(value: boolean | null) {
  emit('override', props.row.slot, Object.fromEntries(fields[active.value].map(field => [field, value])))
}

const protocol = computed(() => active.value === 'ProtocolSpace')
const essence = computed(() => props.row.keyData.SanityTaskType === 'Essence')
const visibleFields = computed(() => protocol.value ? keyFields : ['AutoEssenceMenu', 'CurrentTask'] as const)
const strategyOptions = computed(() => [
  { value: 'Inventory', label: props.t('sanityStrategyInventory') },
  { value: 'MAS', label: props.t('sanityStrategyMas') },
  { value: 'Native', label: props.t('sanityStrategyNative') },
])
const claimModes = computed(() => props.resources?.inventory?.claimModes ?? [])

const customRoutes = computed(() => routeKeys.some(key => data.value[key] != null))
function setRoutes(custom: boolean) {
  const groups = props.resources?.autoCollectGroups ?? []
  const patch = Object.fromEntries(routeKeys.map(key => {
    const matches = groups.filter(group => group.configKey === key)
    return [key, custom && matches.length ? [...new Set(matches.flatMap(group => group.defaultCases))] : null]
  }))
  emit('override', props.row.slot, patch)
}
const daily = computed<string[] | null>(() => {
  try {
    const list = JSON.parse(String(data.value.DailyOnceTasks ?? '[]'))
    return Array.isArray(list) && list.every(name => typeof name === 'string') ? list : null
  } catch {
    return null
  }
})
function toggleDaily(name: string, checked: boolean) {
  if (!daily.value) return
  const next = daily.value.filter(item => item !== name)
  if (checked) next.push(name)
  save('DailyOnceTasks', JSON.stringify(next))
}
</script>

<template>
  <a-form layout="vertical" :colon="false" class="maaend-section-stack detail-page">
    <header class="detail-header">
      <div class="detail-nav">
        <a-button @click="navigate('')">
          <template #icon><ArrowLeftOutlined /></template>{{ t('planBack') }}
        </a-button>
        <span class="detail-divider" aria-hidden="true" />
        <strong>{{ t('planDetail') }}</strong>
        <a-select v-if="rows.length > 1" :value="row.slot" style="min-width: 120px"
          :options="rows.map(({ slot, label }) => ({ value: slot, label }))"
          @change="navigate" />
        <span v-else>{{ row.label }}</span>
        <a-tag v-if="row.slot === currentSlot" color="blue" style="margin-inline-end: 0">{{ t('planActive') }}</a-tag>
      </div>
      <a-button type="text" danger :disabled="disabled || !row.count" @click="clearOverrides">
        <template #icon><UndoOutlined /></template>{{ t('planClear') }}
      </a-button>
    </header>
    <a-alert type="info" show-icon :message="t('planHint')" />
    <div class="workbench">
      <div class="layout">
        <nav :aria-label="t('taskGroups')">
          <section v-for="section in navigation" :key="section.title">
            <h3 class="maaend-sub-title">{{ t(section.title) }}</h3>
            <button v-for="key in section.items" :key="key" type="button"
              :aria-pressed="active === key" @click="switchTab(key)">
              {{ t(key) }}<small v-if="count(key)">{{ count(key) }}</small>
            </button>
          </section>
        </nav>
        <div ref="editor" :key="row.slot + active" class="editor maaend-section-stack">
          <header v-if="active !== 'dailyLimits'">
            <strong>{{ t(active) }}</strong>
            <a-space v-if="group" wrap>
              <a-button size="small" :disabled="disabled" @click="setGroup(true)">{{ t('enableAll') }}</a-button>
              <a-button size="small" :disabled="disabled" @click="setGroup(false)">{{ t('skipAll') }}</a-button>
              <a-button size="small" :disabled="disabled" @click="setGroup(null)">{{ t('inheritAll') }}</a-button>
            </a-space>
          </header>
          <div v-if="group" class="tiles">
            <OverrideField v-for="name in group" :key="name" class="task-card" :title="t(name)"
              :overridden="data['If' + name] != null" :disabled="disabled" :t="t"
              @toggle="save('If' + name, $event ? true : null)">
              <a-space>
                <a-switch :aria-label="t(name)" :checked="data['If' + name] === true" :disabled="disabled"
                  @change="save('If' + name, $event)" />
                {{ t(data['If' + name] ? 'planEnable' : 'planSkip') }}
              </a-space>
            </OverrideField>
          </div>
          <div v-if="protocol || (active === 'AutoEssence' && essence)" class="tiles fields">
            <SanityField v-for="field in visibleFields" :key="field" :field="field" :value="row.keyData"
              :resources="resources" :disabled="disabled" :t="t"
              @change="(name, value) => emit('editKey', row.slot, name, value)" />
          </div>
          <OverrideField v-if="quickTasks.includes(active)" :title="t('planStatus')" :t="t"
            :overridden="data['If' + active] != null" :disabled="disabled"
            @toggle="save('If' + active, $event ? true : null)">
            <a-switch :aria-label="t('planStatus')" :checked="data['If' + active] === true" :disabled="disabled"
              @change="save('If' + active, $event)" />
          </OverrideField>
          <template v-if="protocol">
            <OverrideField :title="t('sanityStrategy')" :overridden="data.sanity_strategy != null"
              :disabled="disabled" :t="t" @toggle="save('sanity_strategy', $event ? 'Inventory' : null)">
              <a-select class="override-input" :options="strategyOptions" :disabled="disabled"
                :value="data.sanity_strategy" @change="save('sanity_strategy', $event)" />
            </OverrideField>
            <OverrideField :title="t('ProtocolSpaceObtainModeClaim')" :disabled="disabled" :t="t"
              :overridden="data.ProtocolSpaceObtainModeClaim != null"
              @toggle="save('ProtocolSpaceObtainModeClaim', $event ? claimModes[0]?.value ?? 'ObtainScaling2' : null)">
              <a-select class="override-input" :options="claimModes" :disabled="disabled"
                :value="data.ProtocolSpaceObtainModeClaim" @change="save('ProtocolSpaceObtainModeClaim', $event)" />
            </OverrideField>
            <OverrideField :title="t('IfAutoUseSpMedication')" :overridden="data.IfAutoUseSpMedication != null"
              :disabled="disabled" :t="t" @toggle="save('IfAutoUseSpMedication', $event ? true : null)">
              <a-switch :aria-label="t('IfAutoUseSpMedication')" :checked="data.IfAutoUseSpMedication === true"
                :disabled="disabled" @change="save('IfAutoUseSpMedication', $event)" />
            </OverrideField>
            <OverrideField :title="t('planMaterials')" :overridden="data.SupplyPlanLimits != null"
              :disabled="disabled" :t="t" @toggle="save('SupplyPlanLimits', $event ? '{}' : null)">
              <InventoryFields v-if="resources?.inventory" :panel="panel" :limits="String(data.SupplyPlanLimits)"
                ref="inventoryField" :remembered="remembered"
                :inventory="resources.inventory" :defaults="defaults" :disabled="disabled" @change="save" />
              <p v-else class="maaend-hint">{{ t('inventoryUnavailable') }}</p>
            </OverrideField>
          </template>
          <template v-else-if="active === 'AutoCollect'">
            <OverrideField :title="t('AutoCollectMode')" :overridden="data.AutoCollectMode != null"
              :disabled="disabled" :t="t" @toggle="save('AutoCollectMode', $event ? 'Distributed' : null)">
              <a-select class="override-input" :options="choices(['Distributed', 'Concentrated'], t)"
                :disabled="disabled" :value="data.AutoCollectMode" @change="save('AutoCollectMode', $event)" />
            </OverrideField>
            <OverrideField :title="t('planRoutes')" :overridden="customRoutes" :t="t"
              :disabled="disabled || (!customRoutes && !resources?.autoCollectGroups.length)" @toggle="setRoutes">
              <CollectRoutes :task="data" :resources="resources" :disabled="disabled" :t="t" @save="save" />
            </OverrideField>
            <p v-if="!customRoutes && !resources?.autoCollectGroups.length" class="maaend-hint">{{ t('routesUnavailable') }}</p>
          </template>
          <template v-else-if="active === 'SeizeDeliveryJobs'">
            <OverrideField :title="t('SeizeDeliveryJobsReward')" :overridden="data.SeizeDeliveryJobsReward != null"
              :disabled="disabled" :t="t" @toggle="save('SeizeDeliveryJobsReward', $event ? 15.9 : null)">
              <a-input-number class="override-input" :aria-label="t('SeizeDeliveryJobsReward')"
                :value="rewardDraft === undefined ? data.SeizeDeliveryJobsReward : rewardDraft"
                :aria-invalid="invalidReward"
                :status="invalidReward ? 'error' : undefined" :step="0.1" :disabled="disabled"
                @update:value="rewardDraft = $event"
                @blur="flushReward" @press-enter="flushReward" />
            </OverrideField>
            <OverrideField :title="t('SeizeDeliveryJobsCommissionSource')" :disabled="disabled" :t="t"
              :overridden="data.SeizeDeliveryJobsCommissionSource != null"
              @toggle="save('SeizeDeliveryJobsCommissionSource', $event ? 'Unlimited' : null)">
              <a-select class="override-input" :options="choices(['Unlimited', 'WulingCity', 'TestArea'], t)"
                :disabled="disabled" :value="data.SeizeDeliveryJobsCommissionSource"
                @change="save('SeizeDeliveryJobsCommissionSource', $event)" />
            </OverrideField>
          </template>
          <OverrideField v-else-if="active === 'dailyLimits'" :title="t(active)" :disabled="disabled" :t="t"
            :overridden="data.DailyOnceTasks != null" @toggle="save('DailyOnceTasks', $event ? '[]' : null)">
            <div class="maaend-section-stack">
              <p class="maaend-hint">{{ t('limitsHint') }}</p>
              <a-alert v-if="!daily" type="error" show-icon :message="t('planInvalidList')" />
              <template v-else>
                <section v-for="(names, key) in dailyGroups" :key="key">
                  <h3 class="maaend-sub-title">{{ t(key) }}</h3>
                  <div class="check-grid">
                    <a-checkbox v-for="name in names" :key="name" :disabled="disabled"
                      :checked="daily.includes(name)" @change="toggleDaily(name, $event.target.checked)">
                      {{ t(name) }}
                    </a-checkbox>
                  </div>
                </section>
              </template>
              <p class="maaend-hint">{{ t('fixedOnce') }} · {{ t('AutoCollect') }} / {{ t('SeizeDeliveryJobs') }}</p>
            </div>
          </OverrideField>
        </div>
      </div>
    </div>
  </a-form>
</template>

<style scoped src="../../styles/workbench.css"></style>
<style scoped>
.detail-page { gap: 16px; padding-top: 8px; }
.detail-header {
  padding: 6px 0 14px;
  border-bottom: 1px solid var(--ant-color-border-secondary);
  gap: 10px 12px;
}
.detail-nav {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
}
.detail-divider { height: 18px; border-inline-start: 1px solid var(--ant-color-border-secondary); }
.detail-nav > strong { font-size: 16px; line-height: 24px; }
header > strong:only-child { margin-inline-start: 0; }
.override-input { width: 100%; max-width: 320px; }
.task-card {
  padding: 14px 16px;
  border: 1px solid var(--ant-color-border-secondary);
  border-radius: 10px;
}
</style>
