<script setup lang="ts">
import { computed, onMounted, ref, shallowRef, watch } from 'vue'
import { SectionCard } from '@auto-mas/ui'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { assertSaved, panelChanges, translate, type ConfigValue } from '../../shared/fields'
import { useOperationStatus } from '../../shared/operations'
import { loadOptions } from '../../shared/api'
import { slotColumns, slotEditable, slotLabel } from '../../shared/keys'
import { buildPlanKey } from '../../shared/planKey'
import type { ResourceOptions } from '../../shared/options'
import type { PlanContext } from '../../shared/types'
import SanityField from '../user/SanityField.vue'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
const { values: config } = panel
const { disabled, error, working, runOperation } = useOperationStatus(panel)
const t = (key: string, params?: Record<string, string | number>) => translate(panel, key, params)

const fields = ['SanityTaskType', 'AutoEssenceMenu', 'CurrentTask', 'RewardsSetOption'] as const
const simpleWidths = [140, 140, 220, 160]
const modes = ['config', 'simple'] as const
const view = ref<(typeof modes)[number]>('config')
const context = shallowRef<PlanContext>()
const resources = shallowRef<ResourceOptions>()
const pendingKeys = new Map<string, Record<string, ConfigValue>>()

watch(
  () => [config.value.Info?.Mode, config.value.Info?.RotateDays, panel.configRevision.value] as const,
  ([mode, rotateDays]) => {
    if (mode === 'ALL' || mode === 'Weekly' || mode === 'Rotate') {
      context.value = { mode, rotateDays: Number(rotateDays) }
    }
  },
  { immediate: true }
)

const label = (key: string) => slotLabel(key, t)

function keyFor(slot: string) {
  const key: unknown = config.value[slot]?.Key
  return key && typeof key === 'object' && !Array.isArray(key) ? key as Record<string, ConfigValue> : {}
}

const optionsEmpty = computed(
  () =>
    resources.value &&
    !resources.value.crisisDrills.length &&
    !resources.value.essenceLocations.length &&
    !resources.value.essenceTargetWeaponGroups.length
)

const tables = computed(() =>
  modes.map(mode => {
    const simple = mode === 'simple'
    const slots = slotColumns(context.value, simple)
    const columns = simple ? fields : slots
    const rows = simple ? slots : fields
    return {
      mode,
      columns: [
        {
          title: t(simple ? 'time' : 'field'),
          dataIndex: 'label',
          key: 'label',
          width: 120,
          fixed: 'left' as const,
          align: 'center' as const,
        },
        ...columns.map((key, index) => ({
          title: label(key),
          key,
          width: simple ? simpleWidths[index] : 160,
          align: 'center' as const,
        })),
      ],
      rows: rows.map(row => ({
        rowKey: row,
        label: label(row),
        cells: Object.fromEntries(columns.map(column => {
          const slot = simple ? row : column
          return [column, {
            slot,
            field: (simple ? column : row) as (typeof fields)[number],
            value: keyFor(slot),
          }]
        })),
      })),
    }
  })
)

function refresh() {
  return runOperation(async () => {
    resources.value = await loadOptions(panel)
  })
}

onMounted(refresh)

function edit(slot: string, field: string, value: ConfigValue) {
  return runOperation(async () => {
    // 同一时刻的字段事件都提交整份 Key；后到的事件须带上尚待宿主回读的修改。
    const next = buildPlanKey(pendingKeys.get(slot) ?? keyFor(slot), { [field]: value })
    pendingKeys.set(slot, next)
    try {
      const changes = panelChanges([{ group: slot, field: 'Key', value: next }])
      assertSaved(await panel.saveConfig(changes))
    } finally {
      if (pendingKeys.get(slot) === next) pendingKeys.delete(slot)
    }
  })
}
</script>

<template>
  <div class="maaend-panel">
    <a-alert v-if="error" type="error" show-icon closable :message="error" @close="error = ''">
      <template #action>
        <a-button size="small" :disabled="working" @click="refresh">{{ t('retry') }}</a-button>
      </template>
    </a-alert>

    <SectionCard v-if="context" variant="plain" :title="t('planView')">
      <template #actions>
        <a-radio-group v-model:value="view" option-type="button" button-style="solid" size="small">
          <a-radio-button value="config">{{ t('planConfig') }}</a-radio-button>
          <a-radio-button value="simple">{{ t('planSimple') }}</a-radio-button>
        </a-radio-group>
      </template>

      <div class="maaend-section-stack">
        <a-alert v-if="optionsEmpty" type="info" show-icon :message="t('planOptionsEmpty')" />

        <div v-for="table in tables" v-show="view === table.mode" :key="table.mode" class="maaend-plan-grid">
          <a-table
            :columns="table.columns"
            :data-source="table.rows"
            row-key="rowKey"
            :pagination="false"
            bordered
            size="middle"
            :scroll="{ x: 'max-content' }"
          >
            <template #bodyCell="{ column, record }">
              <template v-if="column.key === 'label'">{{ record.label }}</template>
              <SanityField
                v-else
                :field="record.cells[column.key].field"
                :value="record.cells[column.key].value"
                :resources="resources"
                :disabled="disabled || !slotEditable(context, record.cells[column.key].slot)"
                :t="t"
                compact
                @change="(field, value) => edit(record.cells[column.key].slot, field, value)"
              />
            </template>
          </a-table>
        </div>
      </div>
    </SectionCard>
  </div>
</template>

<style scoped>
.maaend-plan-grid {
  overflow: hidden;
}

.maaend-plan-grid :deep(.ant-table-cell) {
  vertical-align: middle;
}

.maaend-plan-grid :deep(.ant-select-selector) {
  min-height: 32px;
}
</style>
