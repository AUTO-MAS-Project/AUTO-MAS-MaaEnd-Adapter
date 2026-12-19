<script setup lang="ts">
import { computed, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { type BasicInfoExtraField, BasicInfoBlock, ConfigSourceBlock, GameBindingBlock, NotifyBlock, ScriptHooksBlock } from '@auto-mas/blocks'
import { CalendarOutlined, HistoryOutlined, ImportOutlined } from '@ant-design/icons-vue'
import { FieldLabelWithHint, SectionCard, SwitchTile } from '@auto-mas/ui'
import MaaEndCollectSection from './MaaEndCollectSection.vue'
import ConfigField from '../script/ConfigField.vue'
import MaaEndSanitySection from './MaaEndSanitySection.vue'
import { taskTabSnapshots } from './taskTabSnapshots'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { assertSaved, panelChanges, translate, type ConfigValue } from '../../shared/fields'
import { useOperationStatus } from '../../shared/operations'
import { editorRequest, loadOptions } from '../../shared/api'
import { choices, rewardTasks, taskGroups, type ResourceOptions } from '../../shared/options'
import type { UserContext } from '../../shared/types'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel, { checkpoint: true })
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
const selectedGroupKey = ref('ProtocolSpace')
let contextRevision = 0
let optionsPath: string | null = null
const info = computed(() => config.value.info ?? {})
const taskPlan = computed(() => String(info.value.task_plan ?? 'Fixed'))
const taskPlanEnabled = computed(() => taskPlan.value !== 'Fixed')
const taskPlanChoices = computed(() => {
  const hint = panel.groups.value
    .find(group => group.name === 'info')
    ?.hints.find(item => 'field' in item && item.field === 'task_plan')
  return (hint?.options ?? [])
    .filter(({ value }) => value !== 'Fixed')
    .map(({ value, label }) => ({ value: String(value), label: label ?? String(value) }))
})
const taskPlanSelectOptions = computed(() => {
  const choices = taskPlanChoices.value
  if (taskPlanEnabled.value && !choices.some(option => option.value === taskPlan.value)) {
    return [{ value: taskPlan.value, label: taskPlan.value }, ...choices]
  }
  return choices
})
const lastTaskPlan = ref('')
watch(() => panel.target.userId, () => { lastTaskPlan.value = '' })

function toggleTaskPlan(enabled: boolean) {
  const choices = taskPlanChoices.value
  if (!enabled) {
    if (choices.some(option => option.value === taskPlan.value)) lastTaskPlan.value = taskPlan.value
    return saveInfo('task_plan', 'Fixed')
  }
  const next = choices.find(option => option.value === lastTaskPlan.value)?.value ?? choices[0]?.value
  if (next) return saveInfo('task_plan', next)
}

function openPlans() {
  window.location.hash = '#/plans'
}

function openPlan(planId: string) {
  window.location.hash = `#/plans?planId=${encodeURIComponent(planId)}`
}

const task = computed(() => config.value.Task ?? {})
const rewardField = ref<InstanceType<typeof ConfigField>>()
const sanitySection = ref<InstanceType<typeof MaaEndSanitySection>>()
const editor = ref<HTMLElement>()
const inventoryRemembered = new Map<string, string>()
watch([panel.configRevision, () => panel.target.userId], () => inventoryRemembered.clear())

function switchGroup(key: string) {
  if (key === selectedGroupKey.value) return
  if (rewardField.value?.invalidNumber || sanitySection.value?.hasInvalid) {
    editor.value?.querySelector<HTMLInputElement>('input[aria-invalid="true"], .ant-input-number-status-error input')?.focus()
    return
  }
  selectedGroupKey.value = key
}

const stopRewardGuard = panel.registerBeforeLeave?.(
  () => rewardField.value?.flushNumber() ?? true, { checkpoint: true }
)
onScopeDispose(() => stopRewardGuard?.())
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

const sanityTasks = ['ProtocolSpace', 'AutoEssence']
const fixedOnce = ['AutoCollect', 'SeizeDeliveryJobs']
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
  if (!Array.isArray(parsed) || !parsed.every(item => typeof item === 'string' && item.length)) {
    return { tasks: [], invalid: raw }
  }
  return { tasks: parsed, invalid: '' }
})
const dailyOnce = computed(() => dailyState.value.tasks)
const dailyGroups = computed(() => [
  ...visibleTaskGroups.value,
  { group: 'sanityGroup', names: sanityTasks.filter(canConfigureTask) },
].filter(group => group.names.length))
const dailyNames = computed(() => dailyGroups.value.flatMap(group => group.names))
const dailyCount = computed(() => dailyNames.value.filter(name => dailyOnce.value.includes(name)).length)
const navigation = computed(() => [
  { title: 'sanityGroup', items: sanityTasks.filter(canConfigureTask) },
  { title: 'routineGroup', items: [
    ...visibleTaskGroups.value.map(item => item.group),
    ...fixedOnce.filter(canConfigureTask),
  ] },
  { title: 'executionRules', items: dailyNames.value.length ? ['dailyLimits'] : [] },
].filter(group => group.items.length))
const active = computed(() => {
  const keys = navigation.value.flatMap(group => group.items)
  return keys.includes(selectedGroupKey.value) ? selectedGroupKey.value : keys[0]
})
const showTaskConfig = computed(() =>
  Boolean(context.value && info.value.if_quick_config && supported.value && active.value)
)
const showImport = computed(() => Boolean(context.value?.path && canImportNative.value))
const selectedGroup = computed(() => visibleTaskGroups.value.find(item => item.group === active.value))
function counter(key: string) {
  if (key === 'dailyLimits') return dailyState.value.invalid ? '!' : String(dailyCount.value)
  const group = visibleTaskGroups.value.find(item => item.group === key)
  return group ? enabledCount(group.names) + ' / ' + group.names.length : ''
}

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

// 服务端上下文只在读取配置后更新，编辑中的任务和来源直接从面板草稿读取。
const savedTabs = shallowRef<Record<string, string>>({})
const currentTabs = computed(() => taskTabSnapshots(config.value))
function isTabDirty(key: string) {
  return currentTabs.value[key] !== savedTabs.value[key]
}
watch(panel.configRevision, () => {
  savedTabs.value = taskTabSnapshots(config.value)
  void reload()
}, { immediate: true })
onScopeDispose(() => {
  contextRevision += 1
})

async function retry() {
  error.value = ''
  await reload(true)
}

async function importConfig() {
  const { confirmed } = await panel.confirm({
    title: t('importConfig'),
    message: t('importConfigConfirm'),
    danger: true,
  })
  if (!confirmed || disabled.value || panel.nativeSessionActive?.value || !canImportNative.value) return

  return runOperation(async () => {
    importLoading.value = true
    try {
      await panel.runAction('action', 'import_native')
    } finally {
      importLoading.value = false
    }
  })
}

function edit(changes: Parameters<typeof panelChanges>[0]) {
  const apply = async () => {
    assertSaved(await panel.saveConfig(panelChanges(changes), panel.editPhase))
  }
  return panel.editPhase ? apply().catch(report) : runOperation(apply)
}

function save(field: string, next: ConfigValue) {
  return edit([{ group: 'Task', field, value: next }])
}

function saveInfo(field: 'sanity_strategy' | 'sanity_mode' | 'auto_essence_mode' | 'task_plan', next: string) {
  return edit([{ group: 'info', field, value: next }])
}

/** 组总开关与组内单项共用同一份草稿。 */
function saveGroup(names: string[], enabled: boolean) {
  return edit(names.map(name => ({ group: 'Task', field: `If${name}`, value: enabled })))
}

function enabledCount(names: string[]) {
  return names.filter(name => task.value[`If${name}`] === true).length
}

function toggleDaily(name: string, checked: boolean) {
  if (dailyState.value.invalid) return
  // 仅切换当前任务，保留 CloudWeb 隐藏任务和旧配置项。
  const next = dailyOnce.value.filter(item => item !== name)
  if (checked) next.push(name)
  return save('DailyOnceTasks', JSON.stringify(next))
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
  return edit(changes)
}

</script>

<template>
  <div class="maaend-page">
    <BasicInfoBlock :panel="panel" :extra-fields="extraFields" />

    <GameBindingBlock v-if="!cloudWeb" :panel="panel" />

    <div class="maaend-config-source">
      <ConfigSourceBlock
        :panel="panel"
        :quick-config-readonly="!supported && !info.if_quick_config"
        :base-binding="{ group: 'info', field: 'mode' }"
        :quick-config-binding="{ group: 'info', field: 'if_quick_config' }"
      />
      <a-button
        v-if="!showTaskConfig && showImport"
        class="fallback-import"
        :disabled="disabled || panel.nativeSessionActive?.value"
        :loading="importLoading"
        @click="importConfig"
      >
        <template #icon><ImportOutlined /></template>
        {{ t('importConfig') }}
      </a-button>
    </div>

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

      <SectionCard v-if="showTaskConfig" variant="plain" :title="t('taskConfiguration')">
        <template v-if="showImport || panel.hasBackupTargets?.value" #actions>
          <a-space>
            <a-button
              v-if="showImport"
              size="small"
              :disabled="disabled || panel.nativeSessionActive?.value"
              :loading="importLoading"
              @click="importConfig"
            >
              <template #icon><ImportOutlined /></template>
              {{ t('importConfig') }}
            </a-button>
            <a-button
              v-if="panel.hasBackupTargets?.value"
              size="small"
              :disabled="disabled"
              @click="panel.openRestoreModal?.()"
            >
              <template #icon><HistoryOutlined /></template>
              {{ t('configRestoreTitle') }}
            </a-button>
          </a-space>
        </template>
        <div class="task-plan-bar">
          <FieldLabelWithHint :text="t('taskPlan')" :hint="t('taskPlanHint')" variant="secondary" />
          <a-switch size="small" :checked="taskPlanEnabled"
            :disabled="disabled || (!taskPlanEnabled && !taskPlanChoices.length)"
            @change="(checked: unknown) => toggleTaskPlan(Boolean(checked))" />
          <template v-if="taskPlanEnabled">
            <a-select size="small" :value="taskPlan" :options="taskPlanSelectOptions"
              :disabled="disabled" class="task-plan-select"
              @change="(next: string) => saveInfo('task_plan', next)" />
            <a-button type="link" size="small" @click="openPlan(taskPlan)">
              <template #icon><CalendarOutlined /></template>{{ t('viewPlan') }}
            </a-button>
          </template>
          <span v-else-if="!taskPlanChoices.length" class="task-plan-empty">
            {{ t('taskPlanEmpty') }}
            <a-button type="link" size="small" class="task-plan-create" @click="openPlans">{{ t('createPlan') }}</a-button>
          </span>
        </div>
        <div class="workbench">
          <div class="layout">
            <nav :aria-label="t('taskGroups')">
              <section v-for="group in navigation" :key="group.title">
                <h3 class="maaend-sub-title">{{ t(group.title) }}</h3>
                <button v-for="key in group.items" :key="key" type="button"
                  :aria-pressed="active === key" @click="switchGroup(key)">
                  {{ t(key) }}
                  <span class="nav-meta">
                    <a-badge v-if="isTabDirty(key)" status="warning" :title="t('unsavedChanges')" />
                    <small v-if="counter(key)">{{ counter(key) }}</small>
                  </span>
                </button>
              </section>
            </nav>
            <div ref="editor" class="editor maaend-section-stack">
              <MaaEndSanitySection
                v-if="context && sanityTasks.includes(active)"
                ref="sanitySection"
                :remembered="inventoryRemembered"
                :key="active"
                :protocol="active === 'ProtocolSpace'"
                :panel="panel"
                :context="context"
                :resources="resources"
                :disabled="disabled"
                :t="t"
                @save="save"
                @save-protocol="saveProtocol"
                @save-info="saveInfo"
                @reload="retry"
              />
              <template v-else-if="selectedGroup">
                <header>
                  <strong>{{ t(active) }}</strong>
                  <a-tag color="blue">{{ counter(active) }}</a-tag>
                  <a-space>
                    <a-button size="small" :disabled="disabled" @click="saveGroup(selectedGroup.names, true)">
                      {{ t('enableAll') }}
                    </a-button>
                    <a-button size="small" :disabled="disabled" @click="saveGroup(selectedGroup.names, false)">
                      {{ t('disableAll') }}
                    </a-button>
                  </a-space>
                </header>
                <div class="tiles">
                  <SwitchTile v-for="name in selectedGroup.names" :key="name"
                    :title="t(name)" :checked="task['If' + name] === true" :disabled="disabled"
                    @update:checked="save('If' + name, $event)" />
                </div>
              </template>
              <MaaEndCollectSection v-else-if="active === 'AutoCollect'"
                :panel="panel" :resources="resources" :disabled="disabled" :t="t" @save="save" />
              <template v-else-if="active === 'SeizeDeliveryJobs'">
                <SwitchTile :title="t(active)" :description="t('fixedOnce') + ' · ' + t('seizeDeliveryHint')"
                  :checked="task.IfSeizeDeliveryJobs === true" :disabled="disabled"
                  @update:checked="save('IfSeizeDeliveryJobs', $event)" />
                <a-row v-if="task.IfSeizeDeliveryJobs" :gutter="24">
                  <a-col :xs="24" :sm="12">
                    <ConfigField
                      ref="rewardField"
                      :live="Boolean(panel.editPhase)"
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
              </template>
              <template v-else-if="active === 'dailyLimits'">
                <strong>{{ t(active) }}</strong>
                <p class="maaend-hint">{{ t('limitsHint') }}</p>
                <a-alert v-if="dailyState.invalid" type="error" show-icon
                  :message="t('DailyOnceTasks') + ': ' + dailyState.invalid" />
                <template v-else>
                  <section v-for="{ group, names } in dailyGroups" :key="group">
                    <h3 class="maaend-sub-title">{{ t(group) }}</h3>
                    <div class="check-grid">
                      <a-checkbox v-for="name in names" :key="name" :disabled="disabled"
                        :checked="dailyOnce.includes(name)" @change="toggleDaily(name, $event.target.checked)">
                        {{ t(name) }}
                      </a-checkbox>
                    </div>
                  </section>
                </template>
                <p v-if="fixedOnce.some(canConfigureTask)" class="maaend-hint">
                  {{ t('fixedOnce') }} · {{ fixedOnce.filter(canConfigureTask).map(name => t(name)).join(' / ') }}
                </p>
              </template>
            </div>
          </div>
        </div>
      </SectionCard>
    </a-form>

    <ScriptHooksBlock :panel="panel" />
    <NotifyBlock :panel="panel" />
  </div>
</template>

<style scoped>
.maaend-page { gap: 16px; }
.maaend-config-source :deep(.config-info-section) { margin-bottom: 0; }
.task-plan-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 10px;
  margin-bottom: 12px;
}
.task-plan-select { width: min(220px, 100%); }
.task-plan-empty {
  font-size: 12px;
  color: var(--ant-color-text-tertiary);
  display: inline-flex;
  align-items: center;
}
.task-plan-create { padding-inline: 4px; height: auto; }
.fallback-import { margin-top: 12px; }
.maaend-page > :deep(.ui-section-card--plain) { margin-bottom: 0; }
</style>
<style scoped src="../../styles/workbench.css"></style>
