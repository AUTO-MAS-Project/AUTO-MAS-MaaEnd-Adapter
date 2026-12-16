<script setup lang="ts">
import { computed, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { type BasicInfoExtraField, BasicInfoBlock, ConfigSourceBlock, GameBindingBlock, NotifyBlock, ScriptHooksBlock } from '@auto-mas/blocks'
import { ImportOutlined } from '@ant-design/icons-vue'
import { FieldLabelWithHint, SectionCard, SwitchTile } from '@auto-mas/ui'
import ConfigField from '../script/ConfigField.vue'
import MaaEndSanitySection from './MaaEndSanitySection.vue'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { assertSaved, panelChanges, translate, type ConfigValue } from '../../shared/fields'
import { useOperationStatus } from '../../shared/operations'
import { editorRequest, loadOptions } from '../../shared/api'
import { choices, rewardTasks, taskGroups, type ResourceOptions, type RouteGroup } from '../../shared/options'
import type { UserContext } from '../../shared/types'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
const { values: config } = panel
const { disabled, error, status, report, working, runOperation } = useOperationStatus(panel)
const t = (key: string, params?: Record<string, string | number>) => translate(panel, key, params)

const context = shallowRef<UserContext>()
const resources = shallowRef<ResourceOptions>()
const loading = ref(true)
const importLoading = ref(false)
const canImportNative = computed(() =>
  panel.groups.value.find(group => group.name === 'action')?.hints.some(
    hint => 'field' in hint && hint.field === 'import_native' && 'editable' in hint && hint.editable
  )
)
const selectedGroupKey = ref('Infrastructure')
let contextRevision = 0
let optionsPath: string | null = null
const info = computed(() => config.value.info ?? {})
const task = computed(() => config.value.Task ?? {})
const cloudWeb = computed(() => context.value?.controller === 'CloudWeb')
const supported = computed(
  () =>
    !!resources.value &&
    !!context.value &&
    (cloudWeb.value || resources.value.controllerTypes[context.value.controller] === 'Win32')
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

const selectedGroup = computed(() =>
  visibleTaskGroups.value.find(({ group }) => group === selectedGroupKey.value) ??
  visibleTaskGroups.value[0]
)

const dailyTasks = [...Object.values(taskGroups).flat(), 'ProtocolSpace', 'AutoEssence']
/**
 * 每日限次列表是 JSON 字符串。载荷坏了要让用户看见而不是当成空表，
 * 否则下一次保存会把整份列表清空。
 */
const dailyState = computed<{ tasks: string[]; invalid: string }>(() => {
  const raw = String(task.value.DailyOnceTasks ?? '[]')
  let parsed: unknown
  try {
    parsed = JSON.parse(raw)
  } catch (cause) {
    return { tasks: [], invalid: cause instanceof Error ? cause.message : String(cause) }
  }
  if (!Array.isArray(parsed)) return { tasks: [], invalid: raw }
  return {
    tasks: parsed.filter((item): item is string => typeof item === 'string' && item.length > 0),
    invalid: '',
  }
})
const dailyOnce = computed(() => dailyState.value.tasks)
const dailyChoices = computed(() =>
  choices([...new Set([...dailyTasks, ...dailyOnce.value])].filter(canConfigureTask), t)
)
const extraFields = computed<BasicInfoExtraField[]>(() => {
  const fields = [
    {
      field: 'id',
      hint: cloudWeb.value ? undefined : t('basicAccountIdHint'),
      placeholder: t('basicAccountIdPlaceholder'),
      grid: { md: 8 },
    },
    {
      field: 'password',
      hint: t('basicPasswordHint'),
      placeholder: t('basicPasswordPlaceholder'),
      grid: { md: 8 },
    },
  ]
  if (cloudWeb.value || !resources.value?.servers.length) return fields

  const options = resources.value.servers
  const saved = String(info.value.server ?? '')
  return [
    ...fields,
    {
      field: 'server',
      type: 'select',
      placeholder: t('basicServerPlaceholder'),
      grid: { md: 12, startRow: true },
      options: saved && !options.some(option => option.value === saved)
        ? [{ value: saved, label: saved }, ...options]
        : options,
    },
  ]
})

async function reload(force = false) {
  const revision = ++contextRevision
  if (!resources.value) loading.value = true
  try {
    const next = await editorRequest<UserContext>(panel)
    if (revision !== contextRevision) return
    context.value = next
    if (optionsPath !== next.path) resources.value = undefined
    if (next.path && (force || !resources.value)) {
      loading.value = true
      const options = await loadOptions(panel)
      if (revision !== contextRevision) return
      resources.value = options
      optionsPath = next.path
    }
  } catch (cause) {
    if (revision === contextRevision) report(cause)
  } finally {
    if (revision === contextRevision) loading.value = false
  }
}

watch(
  [
    () => panel.configRevision.value,
    () => info.value.mode,
    () => info.value.if_quick_config,
    () => info.value.sanity_mode,
    () => info.value.auto_essence_mode,
  ],
  () => void reload(),
  { immediate: true }
)
onScopeDispose(() => {
  contextRevision += 1
})

async function retry() {
  error.value = ''
  await reload(true)
}

function importConfig() {
  return runOperation(async () => {
    importLoading.value = true
    try {
      await panel.runAction('action', 'import_native')
    } finally {
      importLoading.value = false
    }
  })
}

function save(field: string, next: ConfigValue) {
  return runOperation(async () => {
    assertSaved(await panel.saveConfig(panelChanges([{ group: 'Task', field, value: next }])))
  })
}

function saveInfo(field: 'sanity_strategy' | 'sanity_mode' | 'auto_essence_mode', next: string) {
  return runOperation(async () => {
    assertSaved(await panel.saveConfig(panelChanges([{ group: 'info', field, value: next }])))
  })
}

/** 组总开关：把组内全部任务一次性写成同一状态。 */
function saveGroup(names: string[], enabled: boolean) {
  return runOperation(async () => {
    const changes = names.map(name => ({ group: 'Task', field: `If${name}`, value: enabled }))
    assertSaved(await panel.saveConfig(changes))
  })
}

function enabledCount(names: string[]) {
  return names.filter(name => task.value[`If${name}`] === true).length
}

function saveDailyOnce(next: ConfigValue) {
  const selected = (next as string[] | null) ?? []
  const merged = cloudWeb.value
    ? [
        ...dailyOnce.value.filter(name => !canConfigureTask(name) || selected.includes(name)),
        ...selected.filter(name => !dailyOnce.value.includes(name)),
      ]
    : selected
  return save('DailyOnceTasks', JSON.stringify(merged))
}

/**
 * 联动保存：切换任务类型 / 具体任务时，若新任务不支持奖励组 A/B，
 * 同步把奖励组归位到 A，避免留下上一个任务类型的残留值。
 */
function saveProtocol(field: string, next: ConfigValue) {
  const changes = [{ group: 'Task', field, value: next }]
  if (
    field === 'SanityTaskType' ||
    ['OperatorProgression', 'WeaponProgression', 'CrisisDrills'].includes(field)
  ) {
    const type = field === 'SanityTaskType' ? String(next) : field
    const selected = field === 'SanityTaskType' ? task.value[type] : next
    if (!rewardTasks.has(String(selected))) {
      changes.push({ group: 'Task', field: 'RewardsSetOption', value: 'RewardsSetA' })
    }
  }
  return runOperation(async () => {
    assertSaved(await panel.saveConfig(panelChanges(changes)))
  })
}

function routeValues(group: RouteGroup) {
  return (
    (task.value[group.configKey] as string[] | null) ??
    (resources.value?.autoCollectGroups ?? [])
      .filter(item => item.configKey === group.configKey)
      .flatMap(item => item.defaultCases)
  )
}

function selectedRoutes(group: RouteGroup) {
  const values = routeValues(group)
  return group.options.map(option => option.value).filter(value => values.includes(value))
}

function saveRoutes(group: RouteGroup, selected: string[]) {
  const existing = new Set(group.options.map(option => option.value))
  const next = [
    ...new Set([...routeValues(group).filter(value => !existing.has(value)), ...selected]),
  ]
  return save(group.configKey, next)
}

function toggleRoute(group: RouteGroup, value: string, enabled: boolean) {
  const selected = selectedRoutes(group)
  return saveRoutes(group, enabled ? [...selected, value] : selected.filter(item => item !== value))
}
</script>

<template>
  <div class="maaend-page">
    <BasicInfoBlock :panel="panel" :extra-fields="extraFields" />

    <GameBindingBlock v-if="!cloudWeb" :panel="panel" />

    <a-form layout="vertical" :colon="false" class="maaend-config-source">
      <ConfigSourceBlock
        :panel="panel"
        :quick-config-readonly="!supported && !info.if_quick_config"
        :base-binding="{ group: 'info', field: 'mode' }"
        :quick-config-binding="{ group: 'info', field: 'if_quick_config' }"
      />
      <a-button
        v-if="context?.path && canImportNative"
        :disabled="disabled || panel.nativeSessionActive?.value"
        :loading="importLoading"
        @click="importConfig"
      >
        <template #icon><ImportOutlined /></template>
        {{ t('importConfig') }}
      </a-button>
    </a-form>

    <a-form layout="vertical" :colon="false" class="maaend-panel">
      <a-alert v-if="error" type="error" show-icon closable :message="error" @close="error = ''">
        <template #action>
          <a-button size="small" :disabled="working" @click="retry">{{ t('retry') }}</a-button>
        </template>
      </a-alert>
      <a-alert v-if="status" type="success" show-icon closable :message="status" @close="status = ''" />
      <a-spin v-if="loading" />
      <a-alert v-else-if="context && !context.path" type="info" show-icon :message="t('chooseInstall')" />
      <a-alert v-else-if="resources && !supported" type="warning" show-icon :message="t('win32Only')" />
      <a-alert v-if="cloudWeb" type="info" show-icon :message="t('cloudWebAccountHint')" />

      <template v-if="context && info.if_quick_config && supported">
        <section v-if="selectedGroup || dailyChoices.length" class="task-config-section">
          <h2 class="section-heading">{{ t('taskConfiguration') }}</h2>
          <div v-if="selectedGroup" class="task-editor-layout">
            <div class="task-list-column">
              <div class="column-header">{{ t('taskGroups') }}</div>
              <div class="task-group-list" role="group" :aria-label="t('taskGroups')">
                <button
                  v-for="{ group, names } in visibleTaskGroups"
                  :key="group"
                  type="button"
                  class="task-group-row"
                  :class="{ 'task-group-selected': group === selectedGroup.group }"
                  :aria-pressed="group === selectedGroup.group"
                  @click="selectedGroupKey = group"
                >
                  <span class="task-title">{{ t(group) }}</span>
                  <span class="group-count">{{ enabledCount(names) }} / {{ names.length }}</span>
                </button>
              </div>
            </div>
            <div class="task-option-column">
              <div class="column-header">
                <span>{{ t(selectedGroup.group) }}</span>
                <a-tooltip v-if="selectedGroup.names.length > 1" :title="t('enableTaskGroup')">
                  <a-switch
                    size="small"
                    :checked="enabledCount(selectedGroup.names) === selectedGroup.names.length"
                    :disabled="disabled"
                    :aria-label="t('enableTaskGroup')"
                    @change="(next: boolean) => saveGroup(selectedGroup.names, next)"
                  />
                </a-tooltip>
              </div>
              <div class="task-option-panel">
                <a-tooltip
                  v-for="name in selectedGroup.names"
                  :key="name"
                  :title="t(task['If' + name] === true ? 'taskRuns' : 'taskSkipped')"
                >
                  <SwitchTile
                    :title="t(name)"
                    :checked="task['If' + name] === true"
                    :disabled="disabled"
                    @update:checked="(next: boolean) => save('If' + name, next)"
                  />
                </a-tooltip>
              </div>
            </div>
          </div>

          <a-collapse v-if="dailyChoices.length" :bordered="false" class="daily-limits">
            <a-collapse-panel key="limits" :header="t('dailyLimits')">
              <a-alert
                v-if="dailyState.invalid"
                type="error"
                show-icon
                :message="`${t('DailyOnceTasks')}: ${dailyState.invalid}`"
              />
              <ConfigField
                v-else
                :label="t('DailyOnceTasks')"
                :value="dailyOnce.filter(canConfigureTask)"
                :groups="[{ label: t('tasks'), value: 'tasks', options: dailyChoices }]"
                :disabled="disabled"
                @change="saveDailyOnce"
              />
            </a-collapse-panel>
          </a-collapse>
        </section>

        <MaaEndSanitySection
          :panel="panel"
          :context="context"
          :resources="resources"
          :disabled="disabled"
          :can-configure="canConfigureTask"
          :t="t"
          @save="save"
          @save-protocol="saveProtocol"
          @save-info="saveInfo"
          @reload="retry"
        />

        <SectionCard v-if="canConfigureTask('AutoCollect')" variant="plain" :title="t('AutoCollect')">
          <a-row :gutter="24" align="middle">
            <a-col :xs="24" :sm="10">
              <a-form-item>
                <template #label>
                  <FieldLabelWithHint :text="t('AutoCollect')" :hint="t('autoCollectHint')" variant="form" />
                </template>
                <a-switch
                  :checked="task.IfAutoCollect === true"
                  :disabled="disabled"
                  :aria-label="t('AutoCollect')"
                  @change="(next: boolean) => save('IfAutoCollect', next)"
                />
              </a-form-item>
            </a-col>
            <a-col v-if="task.IfAutoCollect" :xs="24" :sm="14">
              <a-form-item>
                <template #label>
                  <FieldLabelWithHint
                    :text="t('AutoCollectMode')"
                    :hint="t(task.AutoCollectMode === 'Concentrated' ? 'collectConcentratedHint' : 'collectDistributedHint')"
                    variant="form"
                  />
                </template>
                <a-select
                  :options="choices(['Distributed', 'Concentrated'], t)"
                  :value="task.AutoCollectMode"
                  :disabled="disabled"
                  @change="(next: string) => save('AutoCollectMode', next)"
                />
              </a-form-item>
            </a-col>
          </a-row>

          <template v-if="task.IfAutoCollect">
            <a-form-item>
              <a-alert type="info" show-icon :message="t('collectInventoryHint')" />
            </a-form-item>
            <a-alert v-if="!resources?.autoCollectGroups.length" type="warning" show-icon :message="t('routesUnavailable')" />
            <div v-else class="route-panel-list">
              <div
                v-for="group in resources.autoCollectGroups"
                :key="`${group.configKey}:${group.regionLabel}:${group.value}`"
                class="route-panel"
              >
                <div class="route-panel-header">
                  <span class="route-panel-name">{{ [group.regionLabel, group.label].filter(Boolean).join(' · ') }}</span>
                  <span class="route-panel-count">{{ t('routeSelectedCount', { n: selectedRoutes(group).length, m: group.options.length }) }}</span>
                  <span class="route-panel-actions">
                    <a-button type="link" size="small" :disabled="disabled" @click="saveRoutes(group, group.options.map(option => option.value))">
                      {{ t('selectAllRoutes') }}
                    </a-button>
                    <a-button type="link" size="small" :disabled="disabled" @click="saveRoutes(group, [])">{{ t('clearRoutes') }}</a-button>
                  </span>
                </div>
                <div class="route-card-grid">
                  <a-checkbox
                    v-for="option in group.options"
                    :key="option.value"
                    class="route-card"
                    :checked="routeValues(group).includes(option.value)"
                    :disabled="disabled"
                    @change="toggleRoute(group, option.value, $event.target.checked)"
                  >
                    <span class="route-card-label">{{ option.label }}</span>
                  </a-checkbox>
                </div>
              </div>
            </div>
          </template>
        </SectionCard>

        <SectionCard v-if="canConfigureTask('SeizeDeliveryJobs')" variant="plain" :title="t('Delivery')">
          <a-form-item>
            <template #label>
              <FieldLabelWithHint :text="t('SeizeDeliveryJobs')" :hint="t('seizeDeliveryHint')" variant="form" />
            </template>
            <a-switch
              :checked="task.IfSeizeDeliveryJobs === true"
              :disabled="disabled"
              :aria-label="t('SeizeDeliveryJobs')"
              @change="(next: boolean) => save('IfSeizeDeliveryJobs', next)"
            />
          </a-form-item>
          <a-row v-if="task.IfSeizeDeliveryJobs" :gutter="24">
            <a-col :xs="24" :sm="12">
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
            <a-col :xs="24" :sm="12">
              <ConfigField
                :label="t('SeizeDeliveryJobsCommissionSource')"
                :options="choices(['Unlimited', 'WulingCity', 'TestArea'], t)"
                :value="task.SeizeDeliveryJobsCommissionSource"
                :disabled="disabled"
                @change="save('SeizeDeliveryJobsCommissionSource', $event)"
              />
            </a-col>
          </a-row>
        </SectionCard>
      </template>
    </a-form>

    <a-collapse :bordered="false">
      <a-collapse-panel key="script" :header="t('extraScripts')">
        <ScriptHooksBlock :panel="panel" />
      </a-collapse-panel>
      <a-collapse-panel key="notify" :header="t('notificationSettings')">
        <NotifyBlock :panel="panel" />
      </a-collapse-panel>
    </a-collapse>
  </div>
</template>

<style scoped>
.task-config-section {
  container-type: inline-size;
  margin-bottom: 16px;
}
.task-editor-layout {
  display: grid;
  grid-template-columns: 184px minmax(0, 1fr);
  align-items: start;
  gap: 16px;
}
.task-list-column,
.task-option-column {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.column-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  min-height: 24px;
  margin-bottom: 8px;
  color: var(--ant-color-text);
  font-size: 14px;
  font-weight: 600;
}
.task-group-list {
  overflow: hidden;
  border: 1px solid var(--ant-color-border-secondary);
  border-radius: 8px;
  background: var(--ant-color-bg-container);
}
.task-option-panel {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
}
.group-count {
  flex-shrink: 0;
  font-size: 12px;
  font-weight: 400;
  color: var(--ant-color-text-tertiary);
  font-variant-numeric: tabular-nums;
}
.task-group-row {
  width: 100%;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  min-height: 44px;
  padding: 6px 12px;
  border: none;
  border-bottom: 1px solid var(--ant-color-border-secondary);
  background: var(--ant-color-bg-container);
  color: var(--ant-color-text);
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: background-color 0.2s ease;
}
.task-group-row {
  min-height: 56px;
}
.task-group-row:last-child {
  border-bottom: none;
}
.task-group-row:hover {
  background: var(--ant-color-fill-quaternary);
}
.task-group-selected,
.task-group-selected:hover {
  padding-left: 9px;
  border-left: 3px solid var(--ant-color-primary);
  background: var(--ant-color-primary-bg);
}
.task-title {
  min-width: 0;
  overflow-wrap: anywhere;
  font-weight: 600;
}
.task-group-row:focus-visible {
  outline: 2px solid var(--ant-color-primary);
  outline-offset: -2px;
}
@container (max-width: 1200px) {
  .task-option-panel {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
@container (max-width: 960px) {
  .task-option-panel {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@container (max-width: 640px) {
  .task-editor-layout {
    grid-template-columns: minmax(0, 1fr);
    gap: 16px;
  }
  .task-group-list {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@container (max-width: 420px) {
  .task-option-panel {
    grid-template-columns: minmax(0, 1fr);
  }
}

.section-heading {
  font-size: 18px;
  font-weight: 600;
  margin: 0 0 12px;
}
.daily-limits {
  margin-top: 16px;
}
.maaend-config-source > .ant-btn {
  margin: 0 16px 12px;
}
.route-panel-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
  width: 100%;
}

.route-panel {
  border: 1px solid var(--ant-color-border-secondary);
  border-radius: 8px;
  padding: 12px 16px 16px;
}

.route-panel-header {
  flex-wrap: wrap;
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.route-panel-name {
  font-size: 14px;
  font-weight: 600;
  color: var(--ant-color-text);
}

.route-panel-count {
  font-size: 12px;
  color: var(--ant-color-text-secondary);
}

.route-panel-actions {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
}

.route-card-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 180px), 1fr));
  gap: 8px;
  width: 100%;
}

.route-card {
  display: flex;
  align-items: center;
  min-width: 0;
  min-height: 44px;
  padding: 6px 12px;
  border: 1px solid var(--ant-color-border-secondary);
  border-radius: 8px;
  background: var(--ant-color-bg-container);
  transition: background-color 0.2s ease;
}

.route-card:hover:not(.ant-checkbox-wrapper-disabled) {
  background: var(--ant-color-fill-quaternary);
}

.route-card:focus-within {
  outline: 2px solid var(--ant-color-primary);
  outline-offset: -2px;
}

.route-card.ant-checkbox-wrapper-disabled {
  cursor: not-allowed;
  opacity: 0.5;
}

.route-card-label {
  min-width: 0;
  overflow-wrap: anywhere;
}
</style>
