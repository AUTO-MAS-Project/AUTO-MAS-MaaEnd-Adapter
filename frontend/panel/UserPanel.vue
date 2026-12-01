<script setup lang="ts">
import { computed, onMounted, shallowRef, watch } from 'vue'
import { ImportOutlined } from '@ant-design/icons-vue'
import { SectionCard } from '@auto-mas/ui'
import { usePanel, type ConfigValue, type HostPluginPanelContext } from './bridge'
import ConfigField from './ConfigField.vue'
import InventoryFields from './InventoryFields.vue'
import SanityField from './SanityField.vue'
import { choices, rewardTasks, taskGroups, type ResourceOptions, type RouteGroup } from './options'

const props = defineProps<{ panel: HostPluginPanelContext }>()
const panel = usePanel(props.panel)
const { config, disabled, working, error, status, t } = panel

type Context = {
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
const context = shallowRef<Context>()
const resources = shallowRef<ResourceOptions>()
let contextRevision = 0
const task = computed(() => config.value.Task ?? {})
const cloudWeb = computed(() => context.value?.controller === 'CloudWeb')
const supported = computed(
  () =>
    cloudWeb.value ||
    !resources.value ||
    resources.value.controllerTypes[context.value?.controller ?? ''] === 'Win32'
)
const cloudWebTasks = computed(() => new Set(resources.value?.cloudWebTasks))
function canConfigureTask(name: string) {
  return !cloudWeb.value || cloudWebTasks.value.has(name)
}
const visibleTaskGroups = computed(() =>
  Object.entries(taskGroups)
    .map(([group, names]) => ({ group, names: names.filter(canConfigureTask) }))
    .filter(({ names }) => names.length)
)
const sanityPlan = computed(() => context.value?.plans[context.value.sanityMode])
const essencePlan = computed(() => context.value?.plans[context.value.essenceMode])
const dailyTasks = [
  ...Object.values(taskGroups)
    .flat()
    .filter(name => name !== 'SeizeDeliveryJobs'),
  'ProtocolSpace',
  'AutoEssence',
]
const dailyOnce = computed(() => {
  const tasks: unknown[] = JSON.parse((task.value.DailyOnceTasks as string) ?? '[]')
  return tasks.filter((item): item is string => typeof item === 'string' && item.length > 0)
})
const dailyChoices = computed(() =>
  choices([...new Set([...dailyTasks, ...dailyOnce.value])].filter(canConfigureTask), t)
)
const serverSummary = computed(() =>
  resources.value?.servers
    .map(option => option.label + (option.label === option.value ? '' : ` (${option.value})`))
    .join(' / ')
)

async function reload() {
  const revision = ++contextRevision
  const next = await panel.editor<Context>()
  const pathChanged = context.value?.path !== next.path
  if (revision !== contextRevision) return
  context.value = next
  if (!next.path || pathChanged) resources.value = undefined
  if (next.path && !resources.value) {
    const options = await panel.options()
    if (revision === contextRevision) resources.value = options
  }
}

onMounted(() => void panel.run(reload))
watch(config, () => {
  void reload().catch(panel.report)
})

function save(field: string, value: ConfigValue) {
  return panel.run(() => panel.saveField('Task', field, value))
}

function saveDailyOnce(value: ConfigValue) {
  const selected = value as string[]
  const next = cloudWeb.value
    ? [
        ...dailyOnce.value.filter(name => !canConfigureTask(name) || selected.includes(name)),
        ...selected.filter(name => !dailyOnce.value.includes(name)),
      ]
    : selected
  return save('DailyOnceTasks', JSON.stringify(next))
}

function saveProtocol(field: string, value: ConfigValue) {
  const changes = [{ group: 'Task', field, value }]
  if (
    field === 'SanityTaskType' ||
    ['OperatorProgression', 'WeaponProgression', 'CrisisDrills'].includes(field)
  ) {
    const type = field === 'SanityTaskType' ? String(value) : field
    const selected = field === 'SanityTaskType' ? task.value[type] : value
    if (!rewardTasks.has(String(selected))) {
      changes.push({ group: 'Task', field: 'RewardsSetOption', value: 'RewardsSetA' })
    }
  }
  return panel.run(() => panel.save(changes))
}

function routeValues(group: RouteGroup) {
  return (
    (task.value[group.configKey] as string[] | null) ??
    resources
      .value!.autoCollectGroups.filter(item => item.configKey === group.configKey)
      .flatMap(item => item.defaultCases)
  )
}

function saveRoutes(group: RouteGroup, selected: ConfigValue) {
  const existing = new Set(group.options.map(option => option.value))
  const next = [
    ...new Set([
      ...routeValues(group).filter(val => !existing.has(val)),
      ...(selected as string[]),
    ]),
  ]
  return save(group.configKey, next)
}

function importConfig() {
  return panel.run(async () => {
    if (!(await panel.confirm(t('importConfirm'), true))) return
    await panel.editor('POST', '/import')
    panel.announce(t('importDone'))
  })
}
</script>

<template>
  <a-form layout="vertical" class="maaend-panel">
    <a-alert
      v-if="error"
      type="error"
      show-icon
      closable
      :message="error"
      @close="error = ''"
    >
      <template #action>
        <a-button size="small" :disabled="working" @click="panel.run(reload)">
          {{ t('retry') }}
        </a-button>
      </template>
    </a-alert>

    <a-alert
      v-if="status"
      type="success"
      show-icon
      closable
      :message="status"
      @close="status = ''"
    />

    <template v-if="context">
      <div v-if="context.path && context.base !== 'native'">
        <a-button :disabled="disabled" :loading="working" @click="importConfig">
          <template #icon><ImportOutlined /></template>
          {{ t('importConfig') }}
        </a-button>
      </div>

      <a-alert v-if="!context.path" type="info" show-icon :message="t('chooseInstall')" />
      <a-alert v-else-if="!supported" type="warning" show-icon :message="t('win32Only')" />
      <a-alert v-if="cloudWeb" type="info" show-icon :message="t('cloudWebAccountHint')" />
      <a-alert
        v-else-if="serverSummary && supported"
        type="info"
        show-icon
        :message="`${t('servers')} · ${serverSummary}`"
      />

      <template v-if="context.quickConfig && supported">
        <SectionCard
          v-if="visibleTaskGroups.length || dailyChoices.length"
          variant="plain"
          :title="t('tasks')"
        >
          <div class="maaend-section-stack">
            <div v-for="{ group, names } in visibleTaskGroups" :key="group">
              <div class="maaend-sub-title">{{ t(group) }}</div>
              <a-row :gutter="[16, 12]">
                <a-col v-for="name in names" :key="name" :xs="24" :md="12" :lg="8">
                  <ConfigField
                    :label="t(name)"
                    type="checkbox"
                    :value="task['If' + name]"
                    :disabled="disabled"
                    @change="save('If' + name, $event)"
                  />
                </a-col>
              </a-row>
            </div>

            <a-row
              v-if="task.IfSeizeDeliveryJobs && canConfigureTask('SeizeDeliveryJobs')"
              :gutter="24"
              style="margin-top: 8px"
            >
              <a-col :xs="24" :md="12">
                <ConfigField
                  :label="t('SeizeDeliveryJobsCommissionSource')"
                  :options="choices(['Unlimited', 'WulingCity', 'TestArea'], t)"
                  :value="task.SeizeDeliveryJobsCommissionSource"
                  :disabled="disabled"
                  @change="save('SeizeDeliveryJobsCommissionSource', $event)"
                />
              </a-col>
              <a-col :xs="24" :md="12">
                <ConfigField
                  :label="t('SeizeDeliveryJobsReward')"
                  type="number"
                  :min="0"
                  :max="9999"
                  :step="0.1"
                  :value="task.SeizeDeliveryJobsReward"
                  :disabled="disabled"
                  @change="save('SeizeDeliveryJobsReward', $event)"
                />
              </a-col>
            </a-row>

            <ConfigField
              v-if="dailyChoices.length"
              :label="t('DailyOnceTasks')"
              :value="dailyOnce"
              :groups="[{ label: t('tasks'), value: 'tasks', options: dailyChoices }]"
              :disabled="disabled"
              @change="saveDailyOnce"
            />
          </div>
        </SectionCard>

        <SectionCard
          v-if="canConfigureTask('ProtocolSpace')"
          variant="plain"
          :title="t('ProtocolSpace')"
        >
          <div class="maaend-section-stack">
            <a-row :gutter="24">
              <a-col :xs="24" :md="12">
                <ConfigField
                  :label="t('ProtocolSpace')"
                  type="checkbox"
                  :value="task.IfProtocolSpace"
                  :disabled="disabled"
                  @change="save('IfProtocolSpace', $event)"
                />
              </a-col>
            </a-row>

            <template v-if="task.IfProtocolSpace">
              <template v-if="context.sanityStrategy === 'Inventory'">
                <InventoryFields
                  v-if="resources?.inventory"
                  :panel="panel"
                  :inventory="resources.inventory"
                  :defaults="context.inventoryDefaults"
                  :disabled="disabled"
                  @change="save"
                />
                <a-alert v-else type="info" show-icon :message="t('inventoryUnavailable')" />
              </template>
              <template v-else-if="context.sanityStrategy === 'MAS'">
                <a-alert
                  v-if="sanityPlan"
                  type="info"
                  show-icon
                  :message="`${t('activePlan')} · ${sanityPlan.name}`"
                />
                <a-row v-if="sanityPlan?.key.SanityTaskType !== 'Essence'" :gutter="24">
                  <a-col
                    v-for="field in ['SanityTaskType', 'CurrentTask', 'RewardsSetOption'] as const"
                    :key="field"
                    :xs="24"
                    :md="12"
                  >
                    <SanityField
                      :field="field"
                      :value="sanityPlan?.key ?? task"
                      :resources="resources"
                      mode="protocol"
                      :disabled="disabled || !!sanityPlan"
                      :t="t"
                      @change="saveProtocol"
                    />
                  </a-col>
                </a-row>
                <a-alert v-else type="info" show-icon :message="t('Essence')" />
              </template>
              <a-alert v-else type="info" show-icon :message="t('nativeHint')" />
            </template>
          </div>
        </SectionCard>

        <SectionCard
          v-if="canConfigureTask('AutoEssence')"
          variant="plain"
          :title="t('AutoEssence')"
        >
          <div class="maaend-section-stack">
            <a-row :gutter="24">
              <a-col :xs="24" :md="12">
                <ConfigField
                  :label="t('AutoEssence')"
                  type="checkbox"
                  :value="task.IfAutoEssence"
                  :disabled="disabled"
                  @change="save('IfAutoEssence', $event)"
                />
              </a-col>
            </a-row>

            <template v-if="task.IfAutoEssence">
              <a-alert
                v-if="essencePlan"
                type="info"
                show-icon
                :message="`${t('activePlan')} · ${essencePlan.name}`"
              />
              <a-alert
                v-if="context.essenceMode === 'Native'"
                type="info"
                show-icon
                :message="t('nativeHint')"
              />
              <a-alert
                v-else-if="essencePlan && essencePlan.key.SanityTaskType !== 'Essence'"
                type="info"
                show-icon
                :message="t('noEssenceToday')"
              />
              <a-row v-else :gutter="24">
                <a-col
                  v-for="field in ['AutoEssenceMenu', 'CurrentTask'] as const"
                  :key="field"
                  :xs="24"
                  :md="12"
                >
                  <SanityField
                    :field="field"
                    :value="essencePlan?.key ?? task"
                    :resources="resources"
                    mode="essence"
                    :disabled="disabled || !!essencePlan"
                    :t="t"
                    @change="save"
                  />
                </a-col>
              </a-row>
            </template>
          </div>
        </SectionCard>

        <SectionCard
          v-if="canConfigureTask('AutoCollect')"
          variant="plain"
          :title="t('AutoCollect')"
        >
          <div class="maaend-section-stack">
            <a-row :gutter="24">
              <a-col :xs="24" :md="12">
                <ConfigField
                  :label="t('AutoCollect')"
                  type="checkbox"
                  :value="task.IfAutoCollect"
                  :disabled="disabled"
                  @change="save('IfAutoCollect', $event)"
                />
              </a-col>
            </a-row>

            <template v-if="task.IfAutoCollect">
              <a-row :gutter="24">
                <a-col :xs="24" :md="12">
                  <ConfigField
                    :label="t('AutoCollectMode')"
                    :options="choices(['Distributed', 'Concentrated'], t)"
                    :value="task.AutoCollectMode"
                    :disabled="disabled"
                    @change="save('AutoCollectMode', $event)"
                  />
                </a-col>
              </a-row>
              <a-alert
                v-if="!resources?.autoCollectGroups.length"
                type="info"
                show-icon
                :message="t('routesUnavailable')"
              />
              <a-row v-else :gutter="24">
                <a-col
                  v-for="group in resources.autoCollectGroups"
                  :key="`${group.regionLabel}:${group.value}`"
                  :xs="24"
                  :md="12"
                >
                  <ConfigField
                    :label="[group.regionLabel, group.label].filter(Boolean).join(' · ')"
                    :groups="[group]"
                    :value="routeValues(group)"
                    :disabled="disabled"
                    @change="saveRoutes(group, $event)"
                  />
                </a-col>
              </a-row>
            </template>
          </div>
        </SectionCard>
      </template>
    </template>
  </a-form>
</template>
