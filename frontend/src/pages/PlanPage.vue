<script setup lang="ts">
import { computed, onScopeDispose, ref, shallowReactive, shallowRef, watch } from 'vue'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { ReloadOutlined } from '@ant-design/icons-vue'
import { SectionCard } from '@auto-mas/ui'
import MaaEndPlanTable from '../features/plan/MaaEndPlanTable.vue'
import PlanDetail from '../features/plan/PlanDetail.vue'
import type { Fields, PlanRow } from '../features/plan/plan'
import { editorRequest, loadOptions } from '../shared/api'
import { assertSaved, panelChanges, translate, type ConfigValue } from '../shared/fields'
import { daySlots, slotLabel } from '../shared/keys'
import { useOperationStatus } from '../shared/operations'
import type { ResourceOptions } from '../shared/options'
import { buildPlanKey } from '../shared/planKey'
import type { PlanContext } from '../shared/types'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel, { checkpoint: true })
const { values: config } = panel
const { disabled, error, working, report, runOperation } = useOperationStatus(panel)
const t = (key: string, params?: Record<string, string | number>) => translate(panel, key, params)
const context = shallowRef<PlanContext>()
const resources = shallowRef<ResourceOptions>()
const optionsEmpty = computed(() => resources.value && !resources.value.crisisDrills.length &&
  !resources.value.essenceLocations.length && !resources.value.essenceTargetWeaponGroups.length)

const schedule = computed<PlanContext | undefined>(() => {
  const info = config.value.Info
  const mode = info?.Mode
  if (mode !== 'ALL' && mode !== 'Weekly' && mode !== 'Rotate') return context.value
  return { mode, rotateDays: Number(info.RotateDays ?? context.value?.rotateDays) }
})
const slots = computed(() => schedule.value?.mode === 'ALL' ? ['ALL'] : daySlots(schedule.value))
const currentSlot = computed(() => {
  const saved = context.value
  if (saved?.mode !== schedule.value?.mode ||
    (saved?.mode === 'Rotate' && saved.rotateDays !== schedule.value?.rotateDays)) return
  return saved?.currentSlot
})

let revision = 0
onScopeDispose(() => { revision++ })
function refresh() {
  const request = ++revision
  return runOperation(async () => {
    try {
      const next = await editorRequest<PlanContext>(panel)
      if (request !== revision) return
      context.value = next
      const options = await loadOptions(panel)
      if (request === revision) resources.value = options
    } catch (cause) {
      if (request === revision) report(cause)
    }
  })
}
watch([() => config.value.Info?.Mode, () => config.value.Info?.RotateDays], refresh, { immediate: true })
watch(panel.configRevision, () => {
  if (!currentSlot.value && !working.value) void refresh()
})

const day = ref('')
const rememberedBySlot = new Map<string, Map<string, string>>()
watch([panel.configRevision, () => panel.target.planId], () => rememberedBySlot.clear())
function rememberedFor(slot: string) {
  let remembered = rememberedBySlot.get(slot)
  if (!remembered) {
    remembered = new Map<string, string>()
    rememberedBySlot.set(slot, remembered)
  }
  return remembered
}

watch(() => panel.target.day, target => {
  day.value = target && /^\d+$/.test(target) ? 'Day' + Number(target) : target ?? ''
}, { immediate: true })
watch([slots, day], ([valid, selected]) => {
  if (valid.length && !valid.includes(selected)) day.value = ''
}, { immediate: true })

const pending = shallowReactive(new Map<string, Fields>())
function read(slot: string, field: 'Key' | 'Overrides'): Fields {
  const raw: unknown = pending.get(slot + field) ?? config.value[slot]?.[field]
  return raw && typeof raw === 'object' && !Array.isArray(raw) ? raw as Fields : {}
}
function defined(fields: Fields) {
  return Object.fromEntries(Object.entries(fields).filter(([, value]) => value != null))
}
const rows = computed<PlanRow[]>(() => slots.value.map(slot => {
  const overrides = defined(read(slot, 'Overrides'))
  return { slot, label: slotLabel(slot, t), keyData: read(slot, 'Key'), overrides, count: Object.keys(overrides).length }
}))
const selected = computed(() => rows.value.find(row => row.slot === day.value))
const common = computed(() => ({
  rows: rows.value, resources: resources.value, currentSlot: currentSlot.value, disabled: disabled.value, t,
}))

function edit(group: string, field: 'Key' | 'Overrides', value: Fields) {
  // 整份字段提交，连续编辑时先读取尚待回读的版本。
  const id = group + field
  pending.set(id, value)
  const apply = async () => {
    try {
      assertSaved(await panel.saveConfig(panelChanges([{ group, field, value }]), panel.editPhase))
    } finally {
      if (pending.get(id) === value) pending.delete(id)
    }
  }
  return panel.editPhase ? apply().catch(report) : runOperation(apply)
}
function editKey(slot: string, field: string, value: ConfigValue) {
  return edit(slot, 'Key', buildPlanKey(read(slot, 'Key'), { [field]: value }))
}
function override(slot: string, patch: Fields | null) {
  return edit(slot, 'Overrides', patch ? defined({ ...read(slot, 'Overrides'), ...patch }) : {})
}
</script>

<template>
  <div class="maaend-panel">
    <a-alert v-if="error" type="error" show-icon closable :message="error" @close="error = ''">
      <template #action>
        <a-button size="small" :disabled="working" @click="refresh">{{ t('retry') }}</a-button>
      </template>
    </a-alert>
    <PlanDetail v-if="selected" v-bind="common" :panel="panel" :row="selected"
      :remembered="rememberedFor(selected.slot)"
      :defaults="context?.inventoryDefaults ?? {}"
      @open="day = $event" @edit-key="editKey" @override="override" />
    <SectionCard v-else variant="plain" :title="t('planOverview')">
      <template #actions>
        <a-space>
          <a-tag v-if="currentSlot && rows.length > 1" color="blue">
            {{ t('planCurrent', { day: slotLabel(currentSlot, t) }) }}
          </a-tag>
          <a-button size="small" :loading="working" @click="refresh">
            <template #icon><ReloadOutlined /></template>{{ t('refresh') }}
          </a-button>
        </a-space>
      </template>
      <div class="maaend-section-stack">
        <a-alert v-if="optionsEmpty" type="info" show-icon :message="t('planOptionsEmpty')" />
        <MaaEndPlanTable v-if="rows.length" v-bind="common"
          @open="day = $event" @edit-key="editKey" @override="override" />
      </div>
    </SectionCard>
  </div>
</template>
