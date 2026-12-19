<script setup lang="ts">
import { computed, onScopeDispose, reactive, ref, watch } from 'vue'
import { SearchOutlined } from '@ant-design/icons-vue'
import { NoData } from '@auto-mas/ui'
import type { PluginPanelContext } from '@auto-mas/host'
import { translate, type ConfigValue } from '../../shared/fields'
import { type Option, type ResourceOptions } from '../../shared/options'
import { INVENTORY_CATEGORIES, inventoryCategoryFor } from './inventoryCategories'
import {
  isInventoryTargetActive,
  isInventoryTargetValid,
  readInventoryTargets,
} from './inventoryPlan'

const props = defineProps<{
  panel: PluginPanelContext
  inventory: NonNullable<ResourceOptions['inventory']>
  defaults: Record<string, string>
  disabled: boolean
  limits?: string
  remembered?: Map<string, string>
}>()
const emit = defineEmits<{ change: [field: string, value: ConfigValue] }>()
const t = (key: string, params?: Record<string, string | number>) => translate(props.panel, key, params)
const task = computed(() => props.panel.values.value.Task)
const overrides = computed(() =>
  readInventoryTargets(props.limits ?? task.value?.SupplyPlanLimits)
)
const targets = computed(() =>
  overrides.value === null ? null : { ...props.defaults, ...overrides.value }
)
const unknown = computed(() =>
  Object.keys(overrides.value ?? {}).filter(
    key => !props.inventory.inputs.some(item => item.value === key)
  )
)
const drafts = reactive<Partial<Record<string, string | null>>>({})
const hasInvalid = computed(() => Object.keys(drafts).some(invalidDraft))
defineExpose({ hasInvalid })
const localRemembered = new Map<string, string>()
const rememberedMap = computed(() => props.remembered ?? localRemembered)
watch(() => props.panel.configRevision.value, () => {
  for (const key of Object.keys(drafts)) delete drafts[key]
  rememberedMap.value.clear()
})
const search = ref('')
const plannedOnly = ref(false)
const activeTab = ref<string>(INVENTORY_CATEGORIES[0].key)
const groups = computed(() =>
  INVENTORY_CATEGORIES.map(({ key }) => ({
    key,
    inputs: props.inventory.inputs.filter(item => inventoryCategoryFor(item.value) === key),
  })).filter(group => group.inputs.length)
)
const isActive = (key: string) => isInventoryTargetActive(targets.value?.[key])
const plannedCount = computed(() => props.inventory.inputs.filter(item => isActive(item.value)).length)
const columns = computed(() => [
  { title: t('inventoryMaterial'), dataIndex: 'label', key: 'label' },
  { title: t('inventoryTarget'), key: 'target', width: 160 },
  { title: t('inventoryParticipation'), key: 'participation', width: 120 },
])

watch(groups, next => {
  if (next.length && !next.some(group => group.key === activeTab.value)) {
    activeTab.value = next[0].key
  }
}, { immediate: true })

function filterRows(inputs: Option[]) {
  const query = search.value.trim().toLocaleLowerCase()
  return inputs.filter(item =>
    item.label.toLocaleLowerCase().includes(query) && (!plannedOnly.value || isActive(item.value))
  )
}

function draftValue(key: string) {
  return drafts[key] === undefined ? targets.value?.[key] ?? '0' : drafts[key]
}

function invalidDraft(key: string) {
  return !isInventoryTargetValid(draftValue(key) ?? '0')
}

function updateTarget(key: string, next: string | null) {
  if (props.panel.editPhase && next !== null && isInventoryTargetValid(next)) {
    setTarget(key, next)
  } else {
    drafts[key] = next
  }
}

function setTarget(key: string, next = drafts[key]) {
  if (next === undefined) return
  drafts[key] = next
  flushTargets([key])
}

function flushTargets(keys: string[]) {
  if (!keys.length) return true
  if (overrides.value === null || keys.some(invalidDraft)) return false
  const merged = { ...overrides.value }
  let changed = false
  for (const key of keys) {
    const next = drafts[key] ?? '0'
    const previous = targets.value?.[key] ?? '0'
    const nonzero = next === '0' ? previous : next
    if (isInventoryTargetActive(nonzero)) rememberedMap.value.set(key, nonzero)
    delete drafts[key]
    if (next === previous) continue
    merged[key] = next
    changed = true
  }
  if (changed) emit('change', 'SupplyPlanLimits', JSON.stringify(merged))
  return true
}

const stopGuard = props.panel.registerBeforeLeave?.(
  () => flushTargets(Object.keys(drafts)), { checkpoint: true }
)
onScopeDispose(() => stopGuard?.())

function toggleTarget(key: string, enabled: boolean) {
  if (props.disabled || targets.value === null) return
  const fallback = props.defaults[key]
  const restored = rememberedMap.value.get(key) ?? (isInventoryTargetActive(fallback) ? fallback : '1')
  setTarget(key, enabled ? restored : '0')
}

async function repair() {
  if (overrides.value === null) {
    const { confirmed } = await props.panel.confirm({ message: t('repairTargetsConfirm'), danger: true })
    if (!confirmed) return
  }
  const known = Object.fromEntries(
    Object.entries(overrides.value ?? {}).filter(([name]) => !unknown.value.includes(name))
  )
  emit('change', 'SupplyPlanLimits', JSON.stringify(known))
}
</script>

<template>
  <div class="maaend-section-stack inventory-section">
    <a-alert
      v-if="overrides === null || unknown.length"
      type="error"
      show-icon
      :message="
        overrides === null ? t('invalidTargets') : `${t('unknownTargets')} ${unknown.join(', ')}`
      "
    >
      <template #action>
        <a-button size="small" danger :disabled="disabled" @click="repair">
          {{ t('repairTargets') }}
        </a-button>
      </template>
    </a-alert>

    <div v-if="limits === undefined" class="inventory-preferences">
      <a-form-item :label="t('ProtocolSpaceObtainModeClaim')">
        <a-select
          :options="inventory.claimModes"
          :value="task?.ProtocolSpaceObtainModeClaim"
          :disabled="disabled"
          @change="(next: string) => emit('change', 'ProtocolSpaceObtainModeClaim', next)"
        />
      </a-form-item>
      <a-form-item :label="t('IfAutoUseSpMedication')">
        <a-switch
          :aria-label="t('IfAutoUseSpMedication')"
          :checked="task?.IfAutoUseSpMedication === true"
          :disabled="disabled"
          @change="(next: boolean) => emit('change', 'IfAutoUseSpMedication', next)"
        />
      </a-form-item>
    </div>

    <div class="inventory-panel">
      <div class="inventory-toolbar">
        <div class="inventory-filters">
          <a-input
            v-model:value="search"
            :placeholder="t('searchMaterials')"
            :aria-label="t('searchMaterials')"
            allow-clear
            class="material-search"
          >
            <template #prefix><SearchOutlined /></template>
          </a-input>
          <a-checkbox v-model:checked="plannedOnly">{{ t('plannedOnly') }}</a-checkbox>
        </div>
        <span class="maaend-hint">{{ t('inventoryPlannedCount', { n: plannedCount }) }}</span>
      </div>
      <p class="maaend-hint">{{ t('inventoryTargetHint') }}</p>

      <a-tabs v-if="groups.length" v-model:active-key="activeTab">
        <a-tab-pane v-for="group in groups" :key="group.key">
          <template #tab>
            {{ t(group.key) }}
            <span class="category-count">{{ group.inputs.length }}</span>
          </template>
          <a-table
            :data-source="filterRows(group.inputs)"
            :columns="columns"
            row-key="value"
            :pagination="false"
            :scroll="{ x: 440, y: 360 }"
            size="middle"
          >
            <template #bodyCell="{ column, record }">
              <template v-if="column.key === 'target'">
                <a-input-number
                  class="inventory-target"
                  :value="draftValue(record.value)"
                  string-mode
                  :status="invalidDraft(record.value) ? 'error' : undefined"
                  :disabled="disabled || targets === null"
                  :aria-label="`${record.label} ${t('inventoryTarget')}`"
                  :aria-invalid="invalidDraft(record.value)"
                  @update:value="updateTarget(record.value, $event)"
                  @blur="setTarget(record.value)"
                />
                <div v-if="invalidDraft(record.value)" role="alert" class="inventory-target-error">
                  {{ t('inventoryWholeNumber') }}
                </div>
              </template>
              <a-space v-else-if="column.key === 'participation'">
                <a-switch
                  size="small"
                  :aria-label="`${record.label} ${t('inventoryParticipation')}`"
                  :checked="isActive(record.value)"
                  :disabled="disabled || targets === null"
                  @change="(enabled: boolean) => toggleTarget(record.value, enabled)"
                />
                {{ t(isActive(record.value) ? 'inventoryIncluded' : 'inventoryExcluded') }}
              </a-space>
            </template>
            <template #emptyText><NoData :description="t('inventoryNoMatches')" /></template>
          </a-table>
        </a-tab-pane>
      </a-tabs>
      <NoData v-else :description="t('inventoryNoMatches')" />
    </div>
  </div>
</template>

<style scoped>
.inventory-section {
  width: 100%;
  gap: 14px;
}
.inventory-preferences,
.inventory-panel {
  width: 100%;
  max-width: 760px;
  box-sizing: border-box;
}
.inventory-preferences {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 260px), 1fr));
  gap: 8px 24px;
}
.inventory-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px 16px;
  border: 1px solid var(--ant-color-border-secondary);
  border-radius: 10px;
  background: var(--ant-color-fill-quaternary);
}
.inventory-filters {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  min-width: 0;
}
.inventory-toolbar {
  display: flex;
  align-items: center;
  gap: 8px 12px;
  justify-content: space-between;
  flex-wrap: wrap;
}
.category-count {
  margin-inline-start: 8px;
  color: var(--ant-color-text-tertiary);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.material-search {
  width: 240px;
  max-width: 100%;
}
.inventory-preferences :deep(.ant-form-item) {
  margin-bottom: 0;
}
.inventory-target {
  width: 100%;
}
.inventory-target-error {
  color: var(--ant-color-error);
}
</style>
