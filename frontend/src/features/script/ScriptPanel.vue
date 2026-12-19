<script setup lang="ts">
import { computed, onMounted, onScopeDispose, reactive, shallowRef, watch } from 'vue'
import { GameBindingBlock } from '@auto-mas/blocks'
import { SettingOutlined } from '@ant-design/icons-vue'
import { FieldLabelWithHint, PathPickerField, SectionCard } from '@auto-mas/ui'
import MaaEndHDRField from './MaaEndHDRField.vue'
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
import { editorRequest, loadOptions } from '../../shared/api'
import type { FieldOf } from '../../shared/contracts'
import type { ResourceOptions } from '../../shared/options'
import type { ScriptContext } from '../../shared/types'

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
let contextRevision = 0
const draft = reactive({
  name: '',
  cdk: '',
  WaitTime: null as number | null,
})

const controller = computed(() => readText(panel, 'Game', 'ControllerType'))
const cloudWeb = computed(() => controller.value === 'CloudWeb')
const win32 = computed(
  () => !cloudWeb.value && resources.value?.controllerTypes[controller.value] === 'Win32'
)
const installPath = computed(() => readText(panel, 'Info', 'Path'))
const takeoverEnabled = computed(() => readBool(panel, 'Update', 'TakeoverEnabled'))
const updateChannel = computed<'stable' | 'beta'>(() =>
  readText(panel, 'Update', 'Channel', 'stable') === 'beta' ? 'beta' : 'stable'
)
const packageMode = computed<'full' | 'incremental'>(() =>
  readText(panel, 'Update', 'PackageMode', 'full') === 'incremental' ? 'incremental' : 'full'
)
const closeOnFinish = computed(() => readBool(panel, 'Game', 'CloseOnFinish'))
const setResolution = computed(() => readBool(panel, 'Game', 'SetResolution'))
const autoHDR = computed(() => readText(panel, 'Game', 'AutoHDR', 'Unchanged'))
const runLimits = computed(() => ({
  hard: readNumber(panel, 'Run', 'HardTimeLimit', 120),
  timeout: readNumber(panel, 'Run', 'RunTimeLimit', 10),
  retry: readNumber(panel, 'Run', 'RunTimesLimit', 3),
  daily: readNumber(panel, 'Run', 'ProxyTimesLimit', 0),
  transition: readText(panel, 'Run', 'TaskTransitionMethod', 'NoAction'),
}))

watch(
  [
    () => panel.configRevision.value,
    () => config.value.Info?.Name,
    () => config.value.Update?.MirrorChyanCDK,
    () => config.value.Game?.WaitTime,
  ],
  () => {
    draft.name = readText(panel, 'Info', 'Name')
    draft.cdk = readText(panel, 'Update', 'MirrorChyanCDK')
    draft.WaitTime = readNumber(panel, 'Game', 'WaitTime', 60)
  },
  { immediate: true }
)

async function reload() {
  const revision = ++contextRevision
  if (!resources.value || context.value?.path !== installPath.value) loading.value = true
  try {
    const next = await editorRequest<ScriptContext>(panel)
    if (revision !== contextRevision) return
    if (context.value?.path !== next.path) {
      resources.value = undefined
    }
    context.value = next
    if (next.path && !resources.value) {
      loading.value = true
      const options = await loadOptions(panel)
      if (revision !== contextRevision) return
      resources.value = options
    }
  } catch (cause) {
    if (revision === contextRevision) report(cause)
  } finally {
    if (revision === contextRevision) loading.value = false
  }
}

onMounted(reload)
watch(
  [() => panel.configRevision.value, () => config.value.Info?.Path, controller],
  () => void reload()
)
onScopeDispose(() => { contextRevision += 1 })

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
  return commit('Game', 'ControllerType', next)
}
function blurGameNumber(
  field: 'WaitTime',
  fallback: number
) {
  const next = draft[field] ?? fallback
  draft[field] = next
  if (next !== readNumber(panel, 'Game', field, fallback)) return commit('Game', field, next)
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

async function retryLoad() {
  error.value = ''
  await reload()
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
              <a-switch
                :checked="closeOnFinish"
                :aria-label="t('closeGameAfterTask')"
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
          <a-row :gutter="24">
            <a-col :xs="24" :md="12">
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
                  style="width: 100%"
                  :disabled="disabled"
                  @blur="blurGameNumber('WaitTime', 60)"
                />
              </a-form-item>
            </a-col>
          </a-row>

          <h3 class="maaend-sub-title">{{ t('launchSettings') }}</h3>
          <a-row :gutter="24">
            <a-col :span="24">
              <a-form-item>
                <template #label>{{ t('setResolution') }}</template>
                <a-switch
                  :checked="setResolution"
                  :aria-label="t('setResolution')"
                  :disabled="disabled"
                  @change="(next: boolean) => commit('Game', 'SetResolution', next)"
                />
              </a-form-item>
            </a-col>
          </a-row>
          <MaaEndHDRField
            :value="autoHDR"
            :disabled="disabled"
            :t="t"
            @change="(next: string) => commit('Game', 'AutoHDR', next)"
          />

        </template>

      </a-form>
    </SectionCard>

    <a-form layout="vertical" :colon="false" :disabled="disabled" class="maaend-panel">
      <MaaEndRunConfigSection
        :hard-time-limit="runLimits.hard"
        :run-time-limit="runLimits.timeout"
        :run-times-limit="runLimits.retry"
        :proxy-times-limit="runLimits.daily"
        :task-transition-method="runLimits.transition"
        :panel="panel"
        :disabled="disabled"
        :t="t"
        @save="(key, next) => commit('Run', key, next)"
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
</template>
