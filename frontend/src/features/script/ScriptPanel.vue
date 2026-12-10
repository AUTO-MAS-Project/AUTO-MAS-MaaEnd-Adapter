<script setup lang="ts">
import { computed, onMounted, onScopeDispose, reactive, shallowRef, watch } from 'vue'
import { GameBindingBlock } from '@auto-mas/blocks'
import { SettingOutlined } from '@ant-design/icons-vue'
import { FieldLabelWithHint, PathPickerField, SectionCard, StatusChip } from '@auto-mas/ui'
import MaaEndGameUpdateSection from './MaaEndGameUpdateSection.vue'
import MaaEndHDRField from './MaaEndHDRField.vue'
import MaaEndLauncherSection from './MaaEndLauncherSection.vue'
import MaaEndProgramUpdateSettings from './MaaEndProgramUpdateSettings.vue'
import MaaEndRunConfigSection from './MaaEndRunConfigSection.vue'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import {
  assertSaved,
  panelChanges,
  readBool,
  readNumber,
  readText,
  translate,
  type ConfigValue,
} from '../../shared/fields'
import { useOperationStatus } from '../../shared/operations'
import { detectLauncher, editorRequest, loadOptions } from '../../shared/api'
import { booleanOptions } from '../../shared/booleanOptions'
import type { FieldOf } from '../../shared/contracts'
import type { ResourceOptions } from '../../shared/options'
import type { LauncherSource, ScriptContext, UpdateState } from '../../shared/types'
import { updateRunning, updateTone } from '../../shared/update'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
const { values: config } = panel
const { disabled, error, status, report, working, runOperation } = useOperationStatus(panel)
const t = (key: string, params?: Record<string, string | number>) => translate(panel, key, params)
const canStartNativeSession = computed(() => typeof panel.startNativeSession === 'function')
const startNativeSession = () => panel.startNativeSession?.()
const canImportNative = computed(() =>
  panel.groups.value.find(group => group.name === 'action')?.hints.some(
    hint => 'field' in hint && hint.field === 'import_native' && 'editable' in hint && hint.editable
  )
)
const importConfig = () =>
  runOperation(async () => {
    await panel.runAction('action', 'import_native')
  })

const context = shallowRef<ScriptContext>()
const loading = shallowRef(true)
const resources = shallowRef<ResourceOptions>()
const update = shallowRef<UpdateState | null>(null)
const detecting = shallowRef(false)
const launcherSaving = shallowRef(false)
const detected = shallowRef('')
const launcherError = shallowRef('')
const updatePollError = shallowRef('')
const updateModal = reactive({
  open: false,
  running: false,
  starting: false,
  done: false,
  log: '',
  error: '',
  confirmStop: false,
})
let pollTimer: number | undefined
let disposed = false
let contextRevision = 0
let updateRevision = 0
let launcherRevision = 0

/** 受控草稿：名称、CDK、启动参数与更新时限需要本地输入态，提交时机由失焦决定。 */
const draft = reactive({
  name: '',
  cdk: '',
  arguments: '',
  updateTimeLimit: null as number | null,
  WaitTime: null as number | null,
  RestoreResolutionWidth: null as number | null,
  RestoreResolutionHeight: null as number | null,
})

const controller = computed(() => readText(panel, 'Game', 'ControllerType'))
const cloudWeb = computed(() => controller.value === 'CloudWeb')
const win32 = computed(
  () => !cloudWeb.value && resources.value?.controllerTypes[controller.value] === 'Win32'
)
const native = computed(
  () => resources.value?.launchGameControllers.includes(controller.value) ?? false
)
/** `Client` 是历史迁移值：能力允许时按 MaaEnd 原生启动处理。 */
const launchMode = computed(() => {
  const saved = readText(panel, 'Game', 'LaunchMode', 'Launcher')
  if (saved !== 'Client') return saved
  return native.value ? 'MaaEnd' : 'MAS'
})
const canSetResolution = computed(() =>
  launchMode.value === 'MaaEnd'
    ? native.value
    : (resources.value?.gameSettingControllers.includes(controller.value) ?? false)
)
const boundPath = computed(() => context.value?.executable ?? '')
const launcherSource = computed<LauncherSource>(() =>
  context.value?.launcher ? 'manual' : 'auto'
)
const launcherPath = computed(() => context.value?.launcher || detected.value)
const argumentHint = computed(() =>
  t(launchMode.value === 'MAS' ? 'launchArgumentsHint' : 'launchArgumentsUnsupported')
)

const restoreSelection = computed(() => {
  const resolution = readText(panel, 'Game', 'RestoreResolution', 'Off')
  if (resolution === 'Off' || resolution === 'Original') return resolution
  return readText(panel, 'Game', 'RestoreDisplayType', 'Window')
})
const showRestoreResolution = computed(
  () =>
    readBool(panel, 'Game', 'CloseOnFinish') &&
    restoreSelection.value !== 'Off' &&
    restoreSelection.value !== 'Original'
)
const restoreDisplayOptions = computed(() => {
  const resolution = resources.value?.originalResolution
  const display = resources.value?.originalDisplayType
  return [
    { value: 'Off', label: t('resolutionUnchanged') },
    {
      value: 'Original',
      label:
        resolution && display
          ? t('resolutionOriginal', {
              displayType: t(
                display === 'Fullscreen' ? 'resolutionFullscreen' : 'resolutionWindow'
              ),
              resolution,
            })
          : t('resolutionRestoreOriginal'),
    },
    { value: 'Window', label: t('resolutionWindow') },
    { value: 'Fullscreen', label: t('resolutionFullscreen') },
  ]
})
const restoreResolutionOptions = computed(() => [
  { value: '1920x1080', label: '1920 × 1080' },
  { value: '2560x1440', label: '2560 × 1440' },
  { value: '3840x2160', label: '3840 × 2160' },
  { value: 'Custom', label: t('resolutionCustom') },
])
const resolutionHelp = computed(() =>
  canSetResolution.value
    ? t('launchSettingsHint')
    : t(native.value ? 'resolutionRequiresNative' : 'resolutionUnsupported')
)

/**
 * 模板直接读配置：集中在这里。
 *
 * 配置值可包含递归 `ConfigValue`，模板里逐处 `String(...)` / `Number(...)`
 * 转换既啰嗦又容易漏掉默认值，统一经 `readText` / `readNumber` / `readBool` 收敛。
 */
const installPath = computed(() => readText(panel, 'Info', 'Path'))
const takeoverEnabled = computed(() => readBool(panel, 'Update', 'TakeoverEnabled'))
const updateChannel = computed<'stable' | 'beta'>(() =>
  readText(panel, 'Update', 'Channel', 'stable') === 'beta' ? 'beta' : 'stable'
)
const packageMode = computed<'full' | 'incremental'>(() =>
  readText(panel, 'Update', 'PackageMode', 'full') === 'incremental' ? 'incremental' : 'full'
)
const closeOnFinish = computed(() => readBool(panel, 'Game', 'CloseOnFinish'))
const setResolution = computed(
  () => canSetResolution.value && readBool(panel, 'Game', 'SetResolution')
)
const autoHDR = computed(() => readText(panel, 'Game', 'AutoHDR', 'Unchanged'))
const restoreAutoHDR = computed(() => readText(panel, 'Game', 'RestoreAutoHDR', 'Unchanged'))
const restoreResolution = computed(() => readText(panel, 'Game', 'RestoreResolution'))
const autoUpdateClient = computed(() => readBool(panel, 'Game', 'IfAutoUpdate'))
const runLimits = computed(() => ({
  hard: readNumber(panel, 'Run', 'HardTimeLimit', 120),
  timeout: readNumber(panel, 'Run', 'RunTimeLimit', 10),
  retry: readNumber(panel, 'Run', 'RunTimesLimit', 3),
  daily: readNumber(panel, 'Run', 'ProxyTimesLimit', 0),
  accountSwitch: readText(panel, 'Run', 'AccountSwitchMethod', 'MAAEND'),
  transition: readText(panel, 'Run', 'TaskTransitionMethod', 'NoAction'),
  logBundle: readBool(panel, 'Run', 'IfSaveLogBundle'),
  logBundlePath: readText(panel, 'Run', 'LogBundlePath'),
}))

watch(
  [
    () => panel.configRevision.value,
    () => config.value.Info?.Name,
    () => config.value.Update?.MirrorChyanCDK,
    () => config.value.Game?.Arguments,
    () => config.value.Game?.UpdateTimeLimit,
    () => config.value.Game?.WaitTime,
    () => config.value.Game?.RestoreResolutionWidth,
    () => config.value.Game?.RestoreResolutionHeight,
  ],
  () => {
    draft.name = readText(panel, 'Info', 'Name')
    draft.cdk = readText(panel, 'Update', 'MirrorChyanCDK')
    draft.arguments = readText(panel, 'Game', 'Arguments')
    draft.updateTimeLimit = readNumber(panel, 'Game', 'UpdateTimeLimit', 240)
    draft.WaitTime = readNumber(panel, 'Game', 'WaitTime', 60)
    draft.RestoreResolutionWidth = readNumber(panel, 'Game', 'RestoreResolutionWidth', 1920)
    draft.RestoreResolutionHeight = readNumber(panel, 'Game', 'RestoreResolutionHeight', 1080)
  },
  { immediate: true }
)

async function reload() {
  const revision = ++contextRevision
  if (!resources.value || context.value?.path !== installPath.value) loading.value = true
  try {
    const next = await editorRequest<ScriptContext>(panel)
    if (revision !== contextRevision) return
    if (context.value?.path !== next.path || context.value?.executable !== next.executable) {
      resources.value = undefined
    }
    context.value = next
    if (next.path && !resources.value) {
      loading.value = true
      const options = await loadOptions(panel)
      if (revision !== contextRevision) return
      resources.value = options
    }
    if (resources.value && !controller.value && !panel.locked.value) {
      const fallback =
        resources.value.controllers.find(item => item.value === 'Win32-Front')?.value ??
        resources.value.controllers.find(
          item => resources.value?.controllerTypes[item.value] === 'Win32'
        )?.value
      if (fallback) {
        void runOperation(async () => {
          if (!controller.value) {
            assertSaved(await panel.saveConfig([{ group: 'Game', field: 'ControllerType', value: fallback }]))
          }
        })
      }
    }
  } catch (cause) {
    if (revision === contextRevision) report(cause)
  } finally {
    if (revision === contextRevision) loading.value = false
  }
}

/**
 * 自动识别官方启动器。
 *
 * 只有「由 MAS 或官方启动器拉起游戏」时才需要这条路径：MaaEnd 原生启动走它自带的
 * 启动逻辑，界面上那一栏也不展示。手动指定时不覆盖用户的选择。
 */
async function refreshLauncher() {
  const revision = ++launcherRevision
  launcherError.value = ''
  const detectable =
    win32.value &&
    launchMode.value !== 'MaaEnd' &&
    launcherSource.value === 'auto' &&
    Boolean(boundPath.value)
  if (!detectable) {
    detected.value = ''
    detecting.value = false
    return
  }
  detecting.value = true
  try {
    const result = await detectLauncher(panel)
    if (revision === launcherRevision && !disposed) detected.value = result.launcher_path
  } catch (cause) {
    if (revision === launcherRevision && !disposed) {
      launcherError.value = cause instanceof Error ? cause.message : String(cause)
    }
  } finally {
    if (revision === launcherRevision) detecting.value = false
  }
}

async function refreshUpdate() {
  const revision = ++updateRevision
  window.clearTimeout(pollTimer)
  try {
    const current = cloudWeb.value ? null : await editorRequest<UpdateState | null>(panel, 'GET', '/update')
    if (disposed || revision !== updateRevision) return
    update.value = current
    updateModal.running = updateRunning(current?.status)
    updateModal.done = Boolean(current) && !updateModal.running
    updateModal.log = current?.log ?? ''
    updatePollError.value = ''
  } catch (cause) {
    if (disposed || revision !== updateRevision) return
    updatePollError.value = cause instanceof Error ? cause.message : String(cause)
    pollTimer = window.setTimeout(refreshUpdate, 3000)
    return
  }
  if (updateModal.running) pollTimer = window.setTimeout(refreshUpdate, 1500)
}

/** 弹窗底部的状态胶囊：把「还在跑 / 已完成 / 失败」变成一眼可分的色调。 */
const updateStatus = computed(() => {
  const status = update.value?.status
  return status ? { tone: updateTone(status), label: t(status) } : undefined
})

onMounted(() => {
  void reload()
  void refreshUpdate()
})
watch(
  [() => panel.configRevision.value, () => config.value.Info?.Path, controller],
  () => void reload()
)
watch(cloudWeb, refreshUpdate)
watch([win32, launchMode, boundPath, launcherSource], () => {
  void refreshLauncher()
})
onScopeDispose(() => {
  disposed = true
  contextRevision += 1
  launcherRevision += 1
  updateRevision += 1
  window.clearTimeout(pollTimer)
})

function commit<G extends keyof FieldOf>(group: G, field: FieldOf[G], next: ConfigValue) {
  return runOperation(async () => {
    assertSaved(await panel.saveConfig(panelChanges([{ group, field, value: next }])))
  })
}

async function saveName() {
  if (draft.name === readText(panel, 'Info', 'Name')) return
  await commit('Info', 'Name', draft.name)
}

function saveCdk() {
  if (draft.cdk !== readText(panel, 'Update', 'MirrorChyanCDK')) {
    return commit('Update', 'MirrorChyanCDK', draft.cdk)
  }
}

function pickInstallPath() {
  return runOperation(async () => {
    const { path } = await panel.pickPath({
      mode: 'folder',
      defaultPath: readText(panel, 'Info', 'Path') || undefined,
    })
    if (!path) return
    assertSaved(await panel.saveConfig([{ group: 'Info', field: 'Path', value: path }]))
    await reload()
  })
}

function chooseController(next: ConfigValue) {
  return runOperation(async () => {
    const changes: { group: string; field: string; value: ConfigValue }[] = [
      { group: 'Game', field: 'ControllerType', value: next },
    ]
    if (next !== 'CloudWeb' && resources.value?.controllerTypes[String(next)] === 'Adb') {
      changes.push(
        { group: 'Game', field: 'Path', value: null },
        { group: 'Game', field: 'Arguments', value: '' },
        { group: 'Game', field: 'WaitTime', value: 60 }
      )
    }
    assertSaved(await panel.saveConfig(panelChanges(changes)))
  })
}

function changeLaunchMode(next: string) {
  return commit('Game', 'LaunchMode', next)
}

function selectLauncherPath(clear = false) {
  return runOperation(async () => {
    launcherSaving.value = true
    try {
      const picked = clear ? undefined : await panel.pickPath({
        mode: 'file',
        defaultPath: context.value?.launcher ?? undefined,
        filters: [{ name: 'EXE', extensions: ['exe'] }],
      })
      const path = picked?.path ?? null
      if (!clear && !path) return
      context.value = await editorRequest<ScriptContext>(panel, 'PUT', '/launcher', { path })
      detected.value = ''
      launcherError.value = ''
    } finally {
      launcherSaving.value = false
    }
  })
}

function changeLauncherSource(next: LauncherSource) {
  return selectLauncherPath(next === 'auto')
}

function changeRestoreDisplay(next: string) {
  return runOperation(async () => {
    const changes: { group: string; field: string; value: ConfigValue }[] = []
    if (next === 'Off' || next === 'Original') {
      changes.push({ group: 'Game', field: 'RestoreResolution', value: next })
    } else {
      changes.push({ group: 'Game', field: 'RestoreDisplayType', value: next })
      const current = readText(panel, 'Game', 'RestoreResolution', 'Off')
      if (current === 'Off' || current === 'Original') {
        changes.push({ group: 'Game', field: 'RestoreResolution', value: '1920x1080' })
      }
    }
    assertSaved(await panel.saveConfig(panelChanges(changes)))
  })
}

function blurGameNumber(
  field: 'WaitTime' | 'RestoreResolutionWidth' | 'RestoreResolutionHeight',
  fallback: number
) {
  const next = draft[field] ?? fallback
  draft[field] = next
  if (next !== readNumber(panel, 'Game', field, fallback)) return commit('Game', field, next)
}

async function blurUpdateTimeLimit() {
  const next = draft.updateTimeLimit ?? 240
  draft.updateTimeLimit = next
  if (next !== readNumber(panel, 'Game', 'UpdateTimeLimit', 240)) {
    await commit('Game', 'UpdateTimeLimit', next)
  }
}

function changeAccountSwitch(next: string) {
  return runOperation(async () => {
    if (next === 'MAS') {
      const { confirmed } = await panel.confirm({ message: t('masAccountWarning') })
      if (!confirmed) return
    }
    assertSaved(await panel.saveConfig([{ group: 'Run', field: 'AccountSwitchMethod', value: next }]))
  })
}

function changePackageMode(next: ConfigValue) {
  return runOperation(async () => {
    if (next === 'incremental') {
      const { confirmed } = await panel.confirm({ message: t('incrementalWarning') })
      if (!confirmed) return
    }
    const changes = panelChanges([{ group: 'Update', field: 'PackageMode', value: next }])
    assertSaved(await panel.saveConfig(changes))
  })
}

function pickLogBundlePath() {
  return runOperation(async () => {
    const { path } = await panel.pickPath({
      mode: 'folder',
      defaultPath: readText(panel, 'Run', 'LogBundlePath') || undefined,
    })
    if (!path) return
    assertSaved(await panel.saveConfig([{ group: 'Run', field: 'LogBundlePath', value: path }]))
  })
}

function openUpdateModal() {
  if (updateModal.running) {
    updateModal.open = true
    return
  }
  updateModal.open = true
  updateModal.done = false
  updateModal.log = ''
  updateModal.error = ''
}

async function startUpdate() {
  if (updateModal.starting || updateModal.running) return
  updateModal.starting = true
  updateModal.error = ''
  try {
    const { taskId } = await editorRequest<{ taskId: string }>(panel, 'POST', '/update')
    if (disposed) return
    update.value = { taskId, status: 'pending', log: '' }
    updateModal.done = false
    updateModal.running = true
    await refreshUpdate()
  } catch (cause) {
    updateModal.error = cause instanceof Error ? cause.message : String(cause)
  } finally {
    updateModal.starting = false
  }
}

function abortUpdate() {
  updateModal.confirmStop = false
  return runOperation(async () => {
    const taskId = update.value?.taskId
    if (!updateModal.running || !taskId) return
    updateModal.error = ''
    try {
      await editorRequest(panel, 'POST', `/update/${taskId}/stop`)
    } catch (cause) {
      updateModal.error = cause instanceof Error ? cause.message : String(cause)
      return
    }
    await refreshUpdate()
  })
}

function handleUpdateCancel() {
  if (updateModal.starting) return
  if (updateModal.running) {
    updateModal.confirmStop = true
    return
  }
  updateModal.open = false
  updateModal.done = false
  updateModal.log = ''
}

async function retryLoad() {
  error.value = ''
  await reload()
  await refreshUpdate()
  await refreshLauncher()
}
</script>

<template>
  <div class="maaend-panel">
    <a-alert v-if="error" type="error" show-icon closable :message="error" @close="error = ''">
      <template #action>
        <a-button size="small" :disabled="working" @click="retryLoad">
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

    <SectionCard variant="plain" :title="t('basicInfo')">
      <template v-if="canStartNativeSession || canImportNative" #actions>
        <a-button v-if="canImportNative" :disabled="disabled" @click="importConfig">
          {{ t('importConfig') }}
        </a-button>
        <a-button
          v-if="canStartNativeSession"
          type="primary"
          :disabled="disabled"
          :loading="working || Boolean(panel.nativeSessionLoading?.value)"
          @click="startNativeSession"
        >
          <template #icon><SettingOutlined /></template>
          {{ t('configureNative') }}
        </a-button>
      </template>

      <a-form layout="vertical" :colon="false" :disabled="disabled">
        <a-row :gutter="24">
          <a-col :xs="24" :md="8">
            <a-form-item>
              <template #label>
                <FieldLabelWithHint
                  :text="t('scriptName')"
                  :hint="t('scriptNameHint')"
                  variant="form"
                />
              </template>
              <a-input
                v-model:value="draft.name"
                size="large"
                :placeholder="t('enterScriptName')"
                :disabled="disabled"
                @blur="saveName"
              />
            </a-form-item>
          </a-col>
          <a-col :xs="24" :md="16">
            <a-form-item>
              <template #label>
                <FieldLabelWithHint
                  :text="t('installPath')"
                  :hint="t('installPathHint')"
                  variant="form"
                />
              </template>
              <PathPickerField
                :model-value="installPath"
                mode="folder"
                :disabled="disabled"
                :placeholder="t('pickInstallPath')"
                :pick-label="t('pickFolder')"
                @pick="pickInstallPath"
              />
            </a-form-item>
          </a-col>
        </a-row>
      </a-form>
    </SectionCard>

    <SectionCard variant="plain" :title="t('gameConfiguration')">
      <a-form layout="vertical" :colon="false" :disabled="disabled">
        <a-row :gutter="24">
          <a-col :xs="24" :md="12">
            <a-form-item>
              <template #label>
                <FieldLabelWithHint
                  :text="t('controller')"
                  :hint="t('controllerHint')"
                  variant="form"
                />
              </template>
              <a-select
                :value="controller || undefined"
                :options="resources?.controllers ?? []"
                :placeholder="t('select')"
                :loading="loading"
                size="large"
                style="width: 100%"
                :disabled="disabled || !resources"
                @change="chooseController"
              />
            </a-form-item>
          </a-col>
          <a-col :xs="24" :md="12">
            <a-form-item>
              <template #label>
                <FieldLabelWithHint
                  :text="t('closeGameAfterTask')"
                  :hint="t('closeGameAfterTaskHint')"
                  variant="form"
                />
              </template>
              <a-select
                :value="closeOnFinish"
                :options="booleanOptions(t)"
                size="large"
                style="width: 100%"
                :disabled="disabled"
                @change="(next: boolean) => commit('Game', 'CloseOnFinish', next)"
              />
            </a-form-item>
          </a-col>
        </a-row>
      </a-form>

      <GameBindingBlock v-if="!cloudWeb" :panel="panel" />

      <a-form layout="vertical" :colon="false" :disabled="disabled">
        <a-spin v-if="loading" />
        <a-alert v-else-if="context && !context.path" type="info" show-icon :message="t('chooseInstall')" />

        <a-alert v-else-if="resources && cloudWeb" type="info" show-icon :message="t('cloudWebLaunchHint')" />

        <template v-else-if="win32">
          <MaaEndLauncherSection
            :launch-mode="launchMode"
            :source="launcherSource"
            :path="launcherPath"
            :error="launcherError"
            :detecting="detecting"
            :saving="launcherSaving"
            :disabled="disabled"
            :can-detect="Boolean(boundPath)"
            :capabilities-ready="Boolean(resources)"
            :capabilities-loading="!resources"
            :maa-end-launch-supported="native"
            :t="t"
            @change-launch-mode="changeLaunchMode"
            @change-source="changeLauncherSource"
            @refresh="refreshLauncher"
            @select-file="selectLauncherPath()"
          />

          <a-row :gutter="24">
            <a-col :xs="24" :md="12">
              <a-form-item>
                <template #label>
                  <FieldLabelWithHint
                    :text="t('gamePath')"
                    :hint="t('gamePathHint')"
                    variant="form"
                  />
                </template>
                <a-input :value="boundPath" :placeholder="t('bindGame')" size="large" readonly />
              </a-form-item>
            </a-col>
            <a-col :xs="24" :md="6">
              <a-form-item>
                <template #label>
                  <FieldLabelWithHint
                    :text="t('launchArguments')"
                    :hint="argumentHint"
                    variant="form"
                  />
                </template>
                <a-input
                  v-model:value="draft.arguments"
                  size="large"
                  :placeholder="t('enterLaunchArguments')"
                  :disabled="disabled || launchMode !== 'MAS'"
                  @blur="commit('Game', 'Arguments', draft.arguments)"
                />
                <div v-if="launchMode !== 'MAS'" class="maaend-hint">
                  {{ t('launchArgumentsUnsupported') }}
                </div>
              </a-form-item>
            </a-col>
            <a-col :xs="24" :md="6">
              <a-form-item>
                <template #label>
                  <FieldLabelWithHint
                    :text="t('waitTime')"
                    :hint="t('waitTimeHint')"
                    variant="form"
                  />
                </template>
                <a-input-number
                  v-model:value="draft.WaitTime"
                  :min="60"
                  :max="9999"
                  :precision="0"
                  size="large"
                  style="width: 100%"
                  :disabled="disabled"
                  @blur="blurGameNumber('WaitTime', 60)"
                />
              </a-form-item>
            </a-col>
          </a-row>

          <a-divider orientation="left">{{ t('launchSettings') }}</a-divider>
          <a-row :gutter="24">
            <a-col :span="24">
              <a-form-item :help="resolutionHelp">
                <template #label>{{ t('setResolution') }}</template>
                <a-select
                  :value="setResolution"
                  :options="booleanOptions(t)"
                  size="large"
                  style="width: 100%"
                  :disabled="disabled || !canSetResolution"
                  @change="(next: boolean) => commit('Game', 'SetResolution', next)"
                />
              </a-form-item>
            </a-col>
          </a-row>
          <MaaEndHDRField
            v-if="launchMode === 'MaaEnd'"
            :value="autoHDR"
            :disabled="disabled || !native"
            :t="t"
            @change="(next: string) => commit('Game', 'AutoHDR', next)"
          />

          <template v-if="closeOnFinish">
            <a-divider orientation="left">{{ t('finishSettings') }}</a-divider>
            <a-alert
              v-if="restoreSelection === 'Original' && !boundPath"
              type="warning"
              show-icon
              :message="t('restorePathRequired')"
            />
            <a-row :gutter="24">
              <a-col :xs="24" :md="showRestoreResolution ? 12 : 24">
                <a-form-item :help="t('restoreDisplayTypeHint')">
                  <template #label>{{ t('restoreDisplayType') }}</template>
                  <a-select
                    :value="restoreSelection"
                    :options="restoreDisplayOptions"
                    size="large"
                    style="width: 100%"
                    :disabled="disabled"
                    @change="changeRestoreDisplay"
                  />
                </a-form-item>
              </a-col>
              <a-col v-if="showRestoreResolution" :xs="24" :md="12">
                <a-form-item>
                  <template #label>{{ t('restoreResolution') }}</template>
                  <a-select
                    :value="restoreResolution || undefined"
                    :options="restoreResolutionOptions"
                    size="large"
                    style="width: 100%"
                    :disabled="disabled"
                    @change="(next: string) => commit('Game', 'RestoreResolution', next)"
                  />
                </a-form-item>
              </a-col>
            </a-row>

            <a-row v-if="showRestoreResolution && restoreResolution === 'Custom'" :gutter="24">
              <a-col :xs="24" :md="12">
                <a-form-item>
                  <template #label>{{ t('resolutionWidth') }}</template>
                  <a-input-number
                    v-model:value="draft.RestoreResolutionWidth"
                    :min="1"
                    :max="16384"
                    :precision="0"
                    size="large"
                    style="width: 100%"
                    :disabled="disabled"
                    @blur="blurGameNumber('RestoreResolutionWidth', 1920)"
                  />
                </a-form-item>
              </a-col>
              <a-col :xs="24" :md="12">
                <a-form-item>
                  <template #label>{{ t('resolutionHeight') }}</template>
                  <a-input-number
                    v-model:value="draft.RestoreResolutionHeight"
                    :min="1"
                    :max="16384"
                    :precision="0"
                    size="large"
                    style="width: 100%"
                    :disabled="disabled"
                    @blur="blurGameNumber('RestoreResolutionHeight', 1080)"
                  />
                </a-form-item>
              </a-col>
            </a-row>

            <MaaEndHDRField
              :value="restoreAutoHDR"
              restore
              :disabled="disabled"
              :t="t"
              @change="(next: string) => commit('Game', 'RestoreAutoHDR', next)"
            />
          </template>

          <a-alert
            v-if="updatePollError && !updateModal.open"
            type="warning"
            show-icon
            :message="t('updateUnavailable')"
            :description="updatePollError"
          />
          <MaaEndGameUpdateSection
            v-model:time-limit="draft.updateTimeLimit"
            :auto-update="autoUpdateClient"
            :launcher-mode="launchMode === 'Launcher'"
            :has-path="Boolean(boundPath)"
            :running="updateModal.running"
            :disabled="disabled || updateModal.running"
            :t="t"
            @save="(key, next) => commit('Game', key, next)"
            @timeout-blur="blurUpdateTimeLimit"
            @check="openUpdateModal"
          />
        </template>

        <a-alert v-else-if="resources" type="info" show-icon :message="t('win32Only')" />
      </a-form>
    </SectionCard>

    <a-form layout="vertical" :colon="false" :disabled="disabled" class="maaend-panel">
      <MaaEndRunConfigSection
        :hard-time-limit="runLimits.hard"
        :run-time-limit="runLimits.timeout"
        :run-times-limit="runLimits.retry"
        :proxy-times-limit="runLimits.daily"
        :account-switch-method="runLimits.accountSwitch"
        :task-transition-method="runLimits.transition"
        :log-bundle-enabled="runLimits.logBundle"
        :log-bundle-path="runLimits.logBundlePath"
        :cloud-web="cloudWeb"
        :disabled="disabled"
        :t="t"
        @save="(key, next) => commit('Run', key, next)"
        @account-switch="changeAccountSwitch"
        @toggle-log-bundle="(next: boolean) => commit('Run', 'IfSaveLogBundle', next)"
        @pick-log-bundle-path="pickLogBundlePath"
      />

      <MaaEndProgramUpdateSettings
        :ready="!disabled"
        :enabled="takeoverEnabled"
        :channel="updateChannel"
        :cdk="draft.cdk"
        :package-mode="packageMode"
        :title="t('programUpdate')"
        :hint="t('programUpdateHint')"
        :cdk-hint="t('programUpdateCdkHint')"
        @enabled="(next: boolean) => commit('Update', 'TakeoverEnabled', next)"
        @channel="(next: 'stable' | 'beta') => commit('Update', 'Channel', next)"
        @cdk="(next: string) => (draft.cdk = next)"
        @save-cdk="saveCdk"
        @package-mode="changePackageMode"
      />
    </a-form>
  </div>
  <a-modal
    :open="updateModal.open"
    :title="updateModal.running ? t('updateProgressTitle') : t('updateCheckTitle')"
    :confirm-loading="updateModal.starting"
    :mask-closable="!updateModal.running && !updateModal.starting"
    :closable="!updateModal.running && !updateModal.starting"
    :keyboard="!updateModal.starting"
    width="720px"
    @ok="startUpdate"
    @cancel="handleUpdateCancel"
  >
    <a-alert v-if="updateModal.error" type="error" show-icon :message="updateModal.error" />
    <a-alert
      v-if="updatePollError"
      type="warning"
      show-icon
      :message="t('updateUnavailable')"
      :description="updatePollError"
    />
    <template v-if="updateModal.running || updateModal.done">
      <a-space align="center" class="maaend-update-status">
        <StatusChip v-if="updateStatus" :tone="updateStatus.tone">
          {{ updateStatus.label }}
        </StatusChip>
      </a-space>
      <pre class="maaend-log-pre" tabindex="0">{{ updateModal.log || t('updateConnecting') }}</pre>
    </template>
    <template v-else>
      <a-alert type="info" show-icon :message="t('updateWillStart')" />
    </template>
    <template v-if="updateModal.running || updateModal.done" #footer>
      <a-button v-if="updateModal.running" danger :disabled="working" @click="handleUpdateCancel">
        {{ t('stopUpdate') }}
      </a-button>
      <a-button v-else :disabled="working" @click="handleUpdateCancel">
        {{ t('close') }}
      </a-button>
    </template>
  </a-modal>
  <a-modal
    v-model:open="updateModal.confirmStop"
    :title="t('stopUpdate')"
    :ok-text="t('stopUpdate')"
    ok-type="danger"
    @ok="abortUpdate"
  >
    {{ t('updateAbortConfirm') }}
  </a-modal>
</template>

<style scoped>
.maaend-update-status {
  margin-bottom: 8px;
}
</style>
