<script setup lang="ts">
import { computed, onMounted, onScopeDispose, ref, shallowRef, watch } from 'vue'
import {
  CloseOutlined,
  CloudDownloadOutlined,
  FolderOpenOutlined,
  ReloadOutlined,
  SearchOutlined,
  StopOutlined,
} from '@ant-design/icons-vue'
import { SectionCard, StatusChip } from '@auto-mas/ui'
import ConfigField from './ConfigField.vue'
import { usePanel, type ConfigValue, type HostPluginPanelContext } from './bridge'
import { choices, type Option, type ResourceOptions } from './options'

const props = defineProps<{ panel: HostPluginPanelContext }>()
const panel = usePanel(props.panel)
const { config, configuredSecrets, disabled, working, error, status, t, value } = panel

type Context = { path: string | null; executable: string | null; launcher: string | null }
type Update = {
  taskId: string
  status: 'pending' | 'running' | 'success' | 'error' | 'cancelled'
  log: string
}
const context = shallowRef<Context>()
const resources = shallowRef<ResourceOptions>()
const update = shallowRef<Update | null>(null)
const confirmingStop = ref<string>()
const detected = ref('')
const launcherError = ref('')
const logDirectories = ref<string[]>([])
const updateRunning = computed(
  () => update.value?.status === 'pending' || update.value?.status === 'running'
)
let pollTimer: number | undefined
let disposed = false
let contextRevision = 0
let updateRevision = 0

const controller = computed(() => String(value('Game', 'ControllerType') ?? ''))
const cloudWeb = computed(() => controller.value === 'CloudWeb')
const win32 = computed(
  () => !cloudWeb.value && resources.value?.controllerTypes[controller.value] === 'Win32'
)
const native = computed(
  () => resources.value?.launchGameControllers.includes(controller.value) ?? false
)
const launchMode = computed(() =>
  value('Game', 'LaunchMode') === 'Client'
    ? native.value
      ? 'MaaEnd'
      : 'MAS'
    : value('Game', 'LaunchMode')
)
const launchOptions = computed(() =>
  choices(native.value ? ['MaaEnd', 'Launcher', 'MAS'] : ['MAS', 'Launcher'], t)
)
const canSetResolution = computed(() =>
  launchMode.value === 'MaaEnd'
    ? native.value
    : resources.value?.gameSettingControllers.includes(controller.value)
)

const updateTone = computed<'neutral' | 'info' | 'success' | 'warning' | 'danger'>(() => {
  switch (update.value?.status) {
    case 'running':
    case 'pending':
      return 'info'
    case 'success':
      return 'success'
    case 'error':
      return 'danger'
    case 'cancelled':
      return 'warning'
    default:
      return 'neutral'
  }
})

type Field = {
  group: string
  name: string
  type?: 'checkbox' | 'number'
  min?: number
  max?: number
  options?: string[]
}
const runFields = computed<Field[]>(() => [
  ...(cloudWeb.value
    ? []
    : [{ group: 'Run', name: 'AccountSwitchMethod', options: ['MAAEND', 'MAS'] }]),
  { group: 'Run', name: 'TaskTransitionMethod', options: ['NoAction', 'ExitGame'] },
  { group: 'Run', name: 'ProxyTimesLimit', type: 'number', min: 0, max: 9999 },
  ...['HardTimeLimit', 'RunTimeLimit', 'RunTimesLimit'].map(name => ({
    group: 'Run',
    name,
    type: 'number' as const,
    min: 1,
    max: 9999,
  })),
  { group: 'Run', name: 'IfSaveLogBundle', type: 'checkbox' },
])
const gameFields = computed<Field[]>(() => {
  if (!win32.value) return []
  const fields: Field[] = [
    { group: 'Game', name: 'Arguments' },
    { group: 'Game', name: 'WaitTime', type: 'number', min: 60, max: 9999 },
    { group: 'Game', name: 'CloseOnFinish', type: 'checkbox' },
  ]
  if (canSetResolution.value)
    fields.push({ group: 'Game', name: 'SetResolution', type: 'checkbox' })
  if (launchMode.value === 'MaaEnd')
    fields.push({ group: 'Game', name: 'AutoHDR', options: ['Unchanged', 'Disable', 'Enable'] })
  if (value('Game', 'CloseOnFinish')) {
    fields.push(
      { group: 'Game', name: 'RestoreAutoHDR', options: ['Unchanged', 'Disable', 'Enable'] },
      {
        group: 'Game',
        name: 'RestoreResolution',
        options: ['Off', 'Original', '1920x1080', '2560x1440', '3840x2160', 'Custom'],
      }
    )
    const resolution = value('Game', 'RestoreResolution')
    if (resolution !== 'Off' && resolution !== 'Original') {
      fields.push({ group: 'Game', name: 'RestoreDisplayType', options: ['Window', 'Fullscreen'] })
    }
    if (resolution === 'Custom') {
      for (const name of ['RestoreResolutionWidth', 'RestoreResolutionHeight']) {
        fields.push({ group: 'Game', name, type: 'number', min: 1, max: 16384 })
      }
    }
  }
  return fields
})

function fieldOptions(field: Field): Option[] | undefined {
  return (
    field.options &&
    choices(field.options, key =>
      key === 'MAS' && field.group === 'Run' ? t('masAccountSwitch') : t(key)
    )
  )
}

async function reload() {
  const revision = ++contextRevision
  const next = await panel.editor<Context>()
  if (revision !== contextRevision) return
  const previous = context.value
  if (previous?.path !== next.path || previous?.executable !== next.executable)
    resources.value = undefined
  context.value = next
  if (next.path && !resources.value) {
    const options = await panel.options()
    if (revision === contextRevision) resources.value = options
  }
}

async function refreshUpdate() {
  const revision = ++updateRevision
  if (cloudWeb.value) {
    window.clearTimeout(pollTimer)
    update.value = null
    confirmingStop.value = undefined
    return
  }
  const current = await panel.editor<Update | null>('GET', '/update')
  if (disposed || revision !== updateRevision || cloudWeb.value) return
  update.value = current
  if (!updateRunning.value || current?.taskId !== confirmingStop.value)
    confirmingStop.value = undefined
  window.clearTimeout(pollTimer)
  if (updateRunning.value) {
    pollTimer = window.setTimeout(() => void refreshUpdate().catch(panel.report), 1500)
  }
}

onMounted(
  () =>
    void panel.run(async () => {
      await refreshUpdate()
      await reload()
    })
)
watch(config, () => {
  void reload().catch(panel.report)
})
watch(cloudWeb, () => void refreshUpdate().catch(panel.report))
watch(
  () =>
    win32.value && launchMode.value !== 'MaaEnd' && !context.value?.launcher
      ? context.value?.executable
      : null,
  async (executable, _previous, onCleanup) => {
    detected.value = ''
    launcherError.value = ''
    if (!executable) return
    let current = true
    onCleanup(() => {
      current = false
    })
    try {
      const result = await panel.detectLauncher()
      if (current) detected.value = result.launcher_path
    } catch (cause) {
      if (current) launcherError.value = cause instanceof Error ? cause.message : String(cause)
    }
  }
)
onScopeDispose(() => {
  disposed = true
  window.clearTimeout(pollTimer)
})

function save(group: string, field: string, next: ConfigValue) {
  return panel.run(async () => {
    if (
      field === 'AccountSwitchMethod' &&
      next === 'MAS' &&
      !(await panel.confirm(t('masAccountWarning')))
    )
      return
    if (
      field === 'PackageMode' &&
      next === 'incremental' &&
      !(await panel.confirm(t('incrementalWarning')))
    )
      return
    await panel.saveField(group, field, next)
  })
}

function chooseController(next: ConfigValue) {
  return panel.run(async () => {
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
    await panel.save(changes)
  })
}

function detectLauncher() {
  return panel.run(async () => {
    launcherError.value = ''
    detected.value = (await panel.detectLauncher()).launcher_path
  })
}

function chooseLauncher(clear = false) {
  return panel.run(async () => {
    const path = clear ? null : await panel.pickPath('file', context.value?.launcher ?? undefined)
    if (!clear && !path) return
    context.value = await panel.editor<Context>('PUT', '/launcher', { path })
    detected.value = ''
  })
}

function selectLogPath() {
  return panel.run(async () => {
    const path = await panel.pickPath('folder', value('Run', 'LogBundlePath') as string | undefined)
    if (path) await panel.saveField('Run', 'LogBundlePath', path)
  })
}

type LogBundle = { directories: string[]; needsDirectory: boolean; incompleteCount: number }
function getLogs() {
  return panel.run(async () => {
    let result = await panel.request<LogBundle>('POST', '/maaend/log-bundle', {})
    if (result.needsDirectory) {
      const outputDirectory = await panel.pickPath('folder')
      if (!outputDirectory) return
      result = await panel.request<LogBundle>('POST', '/maaend/log-bundle', { outputDirectory })
    }
    logDirectories.value = result.directories
    if (!result.directories.length) panel.announce(t('noLogs'), 'info')
    if (result.incompleteCount)
      panel.announce(`${t('logsIncomplete')} ${result.incompleteCount}`, 'info')
  })
}

function startUpdate() {
  return panel.run(async () => {
    if (!(await panel.confirm(t('checkUpdateConfirm')))) return
    await panel.editor('POST', '/update')
    await refreshUpdate()
  })
}

function stopUpdate(taskId: string) {
  return panel.run(async () => {
    await panel.editor('POST', `/update/${taskId}/stop`)
    confirmingStop.value = undefined
    await refreshUpdate()
  })
}

function retryLoad() {
  return panel.run(async () => {
    await reload()
    await refreshUpdate()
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
        <a-button size="small" :disabled="working" @click="retryLoad">
          {{ t('retry') }}
        </a-button>
      </template>
    </a-alert>

    <a-alert
      v-if="status"
      type="info"
      show-icon
      closable
      :message="status"
      @close="status = ''"
    />

    <SectionCard variant="plain" :title="t('game')">
      <a-row v-if="resources" :gutter="24">
        <a-col :xs="24" :md="12">
          <ConfigField
            :label="t('ControllerType')"
            :value="controller || null"
            :options="resources.controllers"
            :placeholder="t('select')"
            :disabled="disabled"
            @change="chooseController"
          />
        </a-col>
      </a-row>
      <a-alert v-else type="info" show-icon :message="t('chooseInstall')" />

      <div v-if="cloudWeb" class="maaend-section-stack" style="margin-top: 12px">
        <a-alert type="info" show-icon :message="t('cloudWebLaunchHint')" />
        <a-row :gutter="24">
          <a-col :xs="24" :md="12">
            <ConfigField
              :label="t('CloseOnFinish')"
              type="checkbox"
              :value="value('Game', 'CloseOnFinish')"
              :disabled="disabled"
              @change="save('Game', 'CloseOnFinish', $event)"
            />
          </a-col>
        </a-row>
      </div>

      <div v-else-if="win32" class="maaend-section-stack">
        <a-row :gutter="24">
          <a-col :xs="24" :md="12">
            <ConfigField
              :label="t('LaunchMode')"
              :value="launchMode"
              :options="launchOptions"
              :disabled="disabled"
              @change="save('Game', 'LaunchMode', $event)"
            />
          </a-col>
          <a-col v-for="field in gameFields" :key="field.name" :xs="24" :md="12">
            <ConfigField
              :label="t(field.name)"
              :type="field.type"
              :min="field.min"
              :max="field.max"
              :options="fieldOptions(field)"
              :value="value(field.group, field.name)"
              :disabled="disabled"
              @change="save(field.group, field.name, $event)"
            />
          </a-col>
        </a-row>

        <a-alert
          v-if="value('Game', 'RestoreResolution') === 'Original' && resources?.originalResolution"
          type="info"
          show-icon
          :message="`${resources.originalResolution}${resources.originalDisplayType ? ' ' + t(resources.originalDisplayType) : ''}`"
        />

        <a-form-item v-if="context?.executable">
          <template #label>
            <span class="maaend-form-label">{{ t('LauncherPath') }}</span>
          </template>
          <a-input-group compact class="maaend-path-group">
            <a-input
              :value="context.launcher || detected"
              size="large"
              readonly
              :disabled="disabled"
            />
            <a-button
              size="large"
              class="maaend-path-btn"
              :disabled="disabled"
              :loading="working"
              @click="chooseLauncher()"
            >
              <template #icon><FolderOpenOutlined /></template>
              {{ t('pickLauncher') }}
            </a-button>
            <a-button
              v-if="context.launcher"
              size="large"
              class="maaend-path-btn"
              :disabled="disabled"
              @click="chooseLauncher(true)"
            >
              <template #icon><CloseOutlined /></template>
              {{ t('clearLauncher') }}
            </a-button>
            <a-button
              v-else-if="launchMode !== 'MaaEnd'"
              size="large"
              class="maaend-path-btn"
              :disabled="disabled"
              :loading="working"
              @click="detectLauncher"
            >
              <template #icon><SearchOutlined /></template>
              {{ t('detectLauncher') }}
            </a-button>
          </a-input-group>
        </a-form-item>

        <a-alert v-else type="info" show-icon :message="t('bindGame')">
          <template #action>
            <a-button size="small" :disabled="disabled" :loading="working" @click="panel.run(reload)">
              <template #icon><ReloadOutlined /></template>
              {{ t('refresh') }}
            </a-button>
          </template>
        </a-alert>

        <a-alert v-if="launcherError" type="error" show-icon :message="launcherError" />
      </div>
    </SectionCard>

    <SectionCard variant="plain" :title="t('run')">
      <a-row :gutter="24">
        <a-col v-for="field in runFields" :key="field.name" :xs="24" :md="12">
          <ConfigField
            :label="t(field.name)"
            :type="field.type"
            :min="field.min"
            :max="field.max"
            :options="fieldOptions(field)"
            :value="value(field.group, field.name)"
            :disabled="disabled"
            @change="save(field.group, field.name, $event)"
          />
        </a-col>
      </a-row>

      <a-form-item v-if="value('Run', 'IfSaveLogBundle')" style="margin-top: 8px">
        <template #label>
          <span class="maaend-form-label">{{ t('LogBundlePath') }}</span>
        </template>
        <a-input-group compact class="maaend-path-group">
          <a-input
            :value="String(value('Run', 'LogBundlePath') || '')"
            :placeholder="t('defaultLogPath')"
            size="large"
            readonly
            :disabled="disabled"
          />
          <a-button
            size="large"
            class="maaend-path-btn"
            :disabled="disabled"
            @click="selectLogPath"
          >
            <template #icon><FolderOpenOutlined /></template>
            {{ t('LogBundlePath') }}
          </a-button>
          <a-button
            v-if="value('Run', 'LogBundlePath')"
            size="large"
            class="maaend-path-btn"
            :disabled="disabled"
            @click="save('Run', 'LogBundlePath', null)"
          >
            {{ t('reset') }}
          </a-button>
        </a-input-group>
      </a-form-item>

      <div class="maaend-section-stack" style="margin-top: 8px">
        <div>
          <a-button :disabled="disabled" :loading="working" @click="getLogs">
            {{ t('getLogs') }}
          </a-button>
        </div>
        <ul v-if="logDirectories.length" class="maaend-log-dirs">
          <li v-for="directory in logDirectories" :key="directory">{{ directory }}</li>
        </ul>
      </div>
    </SectionCard>

    <SectionCard variant="plain" :title="t('programUpdate')">
      <a-row :gutter="24">
        <a-col :xs="24" :md="12">
          <ConfigField
            :label="t('TakeoverEnabled')"
            type="checkbox"
            :value="value('Update', 'TakeoverEnabled')"
            :disabled="disabled"
            @change="save('Update', 'TakeoverEnabled', $event)"
          />
        </a-col>
      </a-row>

      <a-row v-if="value('Update', 'TakeoverEnabled')" :gutter="24" style="margin-top: 12px">
        <a-col :xs="24" :md="12">
          <ConfigField
            :label="t('PackageMode')"
            :options="choices(['full', 'incremental'], t)"
            :value="value('Update', 'PackageMode')"
            :disabled="disabled"
            @change="save('Update', 'PackageMode', $event)"
          />
        </a-col>
        <a-col :xs="24" :md="12">
          <ConfigField
            :label="t('Channel')"
            :options="choices(['stable', 'beta'], t)"
            :value="value('Update', 'Channel')"
            :disabled="disabled"
            @change="save('Update', 'Channel', $event)"
          />
        </a-col>
        <a-col :xs="24" :md="12">
          <ConfigField
            :label="t('MirrorChyanCDK')"
            type="password"
            :placeholder="
              t(
                configuredSecrets.includes('Update.MirrorChyanCDK') ? 'configuredSecret' : 'globalCdk'
              )
            "
            :disabled="disabled"
            @change="save('Update', 'MirrorChyanCDK', $event)"
          />
        </a-col>
        <a-col
          v-if="configuredSecrets.includes('Update.MirrorChyanCDK')"
          :xs="24"
          :md="12"
          style="display: flex; align-items: center"
        >
          <a-button
            size="large"
            danger
            :disabled="disabled"
            @click="save('Update', 'MirrorChyanCDK', '')"
          >
            {{ t('reset') }}
          </a-button>
        </a-col>
      </a-row>
    </SectionCard>

    <SectionCard v-if="!cloudWeb && (win32 || update)" variant="plain" :title="t('gameUpdate')">
      <a-row :gutter="24" align="middle">
        <a-col :xs="24" :md="12">
          <ConfigField
            :label="t('IfAutoUpdate')"
            type="checkbox"
            :value="value('Game', 'IfAutoUpdate')"
            :disabled="disabled || updateRunning"
            @change="save('Game', 'IfAutoUpdate', $event)"
          />
        </a-col>
        <a-col :xs="24" :md="12">
          <ConfigField
            :label="t('UpdateTimeLimit')"
            type="number"
            :min="1"
            :max="9999"
            :value="value('Game', 'UpdateTimeLimit')"
            :disabled="disabled || updateRunning"
            @change="save('Game', 'UpdateTimeLimit', $event)"
          />
        </a-col>
      </a-row>

      <div class="maaend-section-stack" style="margin-top: 8px">
        <a-space wrap align="center">
          <a-button
            v-if="updateRunning"
            danger
            :disabled="working"
            @click="confirmingStop = update?.taskId"
          >
            <template #icon><StopOutlined /></template>
            {{ t('stopUpdate') }}
          </a-button>
          <a-button
            v-else-if="win32"
            type="primary"
            :disabled="disabled"
            :loading="working"
            @click="startUpdate"
          >
            <template #icon><CloudDownloadOutlined /></template>
            {{ t('checkUpdate') }}
          </a-button>
          <StatusChip v-if="update" :tone="updateTone" :label="t(update.status)" />
        </a-space>

        <a-alert v-if="confirmingStop" type="warning" show-icon :message="t('stopUpdateConfirm')">
          <template #action>
            <a-space>
              <a-button
                size="small"
                danger
                type="primary"
                :disabled="working"
                @click="stopUpdate(confirmingStop)"
              >
                {{ t('stopUpdate') }}
              </a-button>
              <a-button size="small" :disabled="working" @click="confirmingStop = undefined">
                {{ t('cancel') }}
              </a-button>
            </a-space>
          </template>
        </a-alert>

        <pre v-if="update?.log" class="maaend-log-pre" tabindex="0">{{ update.log }}</pre>
      </div>
    </SectionCard>
  </a-form>
</template>
