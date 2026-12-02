<script setup lang="ts">
import { computed, onMounted, ref, shallowRef, watch } from 'vue'
import { SectionCard } from '@auto-mas/ui'
import { usePanel, type ConfigValue, type HostPluginPanelContext } from '../../shared/bridge'
import { slotColumns, slotEditable, slotLabel } from '../../shared/keys'
import { buildPlanKey } from '../../shared/planKey'
import type { ResourceOptions } from '../../shared/options'
import type { PlanContext } from '../../shared/types'
import SanityField from '../user/SanityField.vue'

const props = defineProps<{ panel: HostPluginPanelContext }>()
const panel = usePanel(props.panel)
const { config, disabled, error, t, working } = panel

const fields = ['SanityTaskType', 'AutoEssenceMenu', 'CurrentTask', 'RewardsSetOption'] as const
const simpleWidths = [140, 140, 220, 160]
const modes = ['config', 'simple'] as const
const view = ref<(typeof modes)[number]>('config')
const context = shallowRef<PlanContext>()
const resources = shallowRef<ResourceOptions>()

watch(
  () => [config.value.Info?.Mode, config.value.Info?.RotateDays, props.panel.configRevision.value] as const,
  ([mode, rotateDays]) => {
    if (mode === 'ALL' || mode === 'Weekly' || mode === 'Rotate') {
      context.value = { mode, rotateDays: Number(rotateDays) }
    }
  },
  { immediate: true }
)

const label = (key: string) => slotLabel(key, t)

function keyFor(slot: string) {
  return (config.value[slot]?.Key as Record<string, ConfigValue> | undefined) ?? {}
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
  return panel.run(async () => {
    resources.value = await panel.options()
  })
}

onMounted(refresh)

function edit(slot: string, field: string, value: ConfigValue) {
  return panel.run(() =>
    panel.saveField(slot, 'Key', buildPlanKey(keyFor(slot), { [field]: value }))
  )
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
