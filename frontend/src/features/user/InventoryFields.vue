<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { SearchOutlined } from '@ant-design/icons-vue'
import { NoData } from '@auto-mas/ui'
import type { PluginPanelContext } from '@auto-mas/host'
import { translate, type ConfigValue } from '../../shared/fields'
import { choices, type Option, type ResourceOptions } from '../../shared/options'
import { INVENTORY_CATEGORIES, inventoryCategoryFor } from './inventoryCategories'
import {
  INVENTORY_TARGET_MAX,
  isInventoryTargetActive,
  isInventoryTargetValid,
  readInventoryTargets,
} from './inventoryPlan'

const props = defineProps<{
  panel: PluginPanelContext
  inventory: NonNullable<ResourceOptions['inventory']>
  defaults: Record<string, string>
  disabled: boolean
}>()
const emit = defineEmits<{ change: [field: string, value: ConfigValue] }>()
const t = (key: string, params?: Record<string, string | number>) => translate(props.panel, key, params)
const task = computed(() => props.panel.values.value.Task)
const overrides = computed(() =>
  readInventoryTargets(task.value?.SupplyPlanLimits)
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

function setTarget(key: string) {
  const current = overrides.value
  const draft = drafts[key]
  if (current === null || draft === undefined || invalidDraft(key)) return
  const next = draft ?? '0'
  delete drafts[key]
  if (next === (targets.value?.[key] ?? '0')) return
  emit('change', 'SupplyPlanLimits', JSON.stringify({ ...current, [key]: next }))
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

    <div class="inventory-toolbar">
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
    <div class="inventory-summary">
      <span>{{ t('inventoryPlannedCount', { n: plannedCount }) }}</span>
      <span>{{ t('inventoryTargetHint') }}</span>
    </div>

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
          size="middle"
        >
          <template #bodyCell="{ column, record }">
            <template v-if="column.key === 'target'">
              <a-input-number
                class="inventory-target"
                :value="draftValue(record.value)"
                string-mode
                :min="'0'"
                :max="INVENTORY_TARGET_MAX"
                :status="invalidDraft(record.value) ? 'error' : undefined"
                :disabled="disabled || targets === null"
                :aria-label="`${record.label} ${t('inventoryTarget')}`"
                :aria-invalid="invalidDraft(record.value)"
                @update:value="(next: string | null) => (drafts[record.value] = next)"
                @blur="setTarget(record.value)"
              />
              <div v-if="invalidDraft(record.value)" role="alert" class="inventory-target-error">
                {{ t('inventoryWholeNumber') }}
              </div>
            </template>
            <a-badge
              v-else-if="column.key === 'participation'"
              :color="isActive(record.value) ? 'var(--ant-color-primary)' : 'var(--ant-color-text-quaternary)'"
              :text="t(isActive(record.value) ? 'inventoryIncluded' : 'inventoryExcluded')"
            />
          </template>
          <template #emptyText><NoData :description="t('inventoryNoMatches')" /></template>
        </a-table>
      </a-tab-pane>
    </a-tabs>
    <NoData v-else :description="t('inventoryNoMatches')" />

    <a-row :gutter="[24, 16]" class="inventory-preferences">
      <a-col :xs="24" :sm="12">
        <a-form-item :label="t('ProtocolSpaceObtainModeClaim')">
          <a-select
            :options="inventory.claimModes"
            :value="task?.ProtocolSpaceObtainModeClaim"
            :disabled="disabled"
            @change="(next: string) => emit('change', 'ProtocolSpaceObtainModeClaim', next)"
          />
        </a-form-item>
      </a-col>
      <a-col :xs="24" :sm="12">
        <a-form-item :label="t('IfAutoUseSpMedication')">
          <a-select
            :options="choices(['useMedication', 'skipMedication'], t)"
            :value="task?.IfAutoUseSpMedication ? 'useMedication' : 'skipMedication'"
            :disabled="disabled"
            @change="(next: string) => emit('change', 'IfAutoUseSpMedication', next === 'useMedication')"
          />
        </a-form-item>
      </a-col>
    </a-row>
  </div>
</template>

<style scoped>
.inventory-section {
  width: 100%;
}
.inventory-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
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
.inventory-summary {
  display: flex;
  gap: 8px 24px;
  flex-wrap: wrap;
  justify-content: space-between;
  color: var(--ant-color-text-secondary);
  font-size: 12px;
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
