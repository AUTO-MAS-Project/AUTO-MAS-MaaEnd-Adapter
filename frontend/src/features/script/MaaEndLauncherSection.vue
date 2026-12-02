<script setup lang="ts">
import { computed } from 'vue'
import {
  FolderOpenOutlined,
  QuestionCircleOutlined,
  ReloadOutlined,
} from '@ant-design/icons-vue'
import { FieldLabelWithHint } from '@auto-mas/ui'

/**
 * 启动方式与官方启动器路径。
 *
 * 对齐 v5.10.0-beta.1 `MaaEndLauncherSection.vue`：
 * - 启动方式下拉按能力排序，MaaEnd 原生启动不可用时禁用该选项；
 * - 启动器路径分「自动识别 / 手动指定」两种来源，自动识别只展示不落库；
 * - 手动指定通过游戏绑定的 launch_path 保存，由宿主写入。
 */
const props = defineProps<{
  launchMode: string
  source: 'auto' | 'manual'
  path: string
  error: string
  detecting: boolean
  saving: boolean
  disabled: boolean
  canDetect: boolean
  capabilitiesReady: boolean
  capabilitiesLoading: boolean
  maaEndLaunchSupported: boolean
  t: (key: string, params?: Record<string, string | number>) => string
}>()
const emit = defineEmits<{
  changeLaunchMode: [value: string]
  changeSource: [value: 'auto' | 'manual']
  refresh: []
  selectFile: []
}>()

const usesMasLauncher = computed(() => props.launchMode !== 'MaaEnd')
const canConfigureLauncher = computed(
  () => props.capabilitiesReady && (usesMasLauncher.value || props.maaEndLaunchSupported)
)
const nativeLauncherHint = computed(() =>
  props.t(
    !props.capabilitiesReady
      ? 'launchCapabilitiesUnknown'
      : props.maaEndLaunchSupported
        ? 'nativeManualLauncherHint'
        : 'nativeLauncherHint'
  )
)
const nativeLauncherHelp = computed(() =>
  !props.capabilitiesReady || !props.maaEndLaunchSupported
    ? nativeLauncherHint.value
    : props.t(props.source === 'manual' ? 'manualLauncherHelp' : 'nativeLauncherHelp')
)
const recommendedLabel = (name: string, native: boolean) =>
  props.capabilitiesReady && props.maaEndLaunchSupported === native
    ? props.t('recommendedLaunch', { name })
    : name
const launchModeOptions = computed(() => {
  const options = [
    { value: 'Launcher', label: props.t('launcherLaunchViaLauncher') },
    { value: 'MAS', label: recommendedLabel(props.t('launchViaMas'), false) },
    {
      value: 'MaaEnd',
      label: recommendedLabel(props.t('launchViaMaaEnd'), true),
      disabled: !props.capabilitiesReady || !props.maaEndLaunchSupported,
    },
  ]
  if (!props.capabilitiesReady) return options
  const recommended = props.maaEndLaunchSupported ? 'MaaEnd' : 'MAS'
  return options.sort(
    (left, right) => Number(right.value === recommended) - Number(left.value === recommended)
  )
})
const launchHint = computed(() => {
  const description = props.t(
    props.launchMode === 'MaaEnd'
      ? 'nativeModeHint'
      : props.launchMode === 'MAS'
        ? 'masModeHint'
        : 'launcherModeHint'
  )
  const limitation = !props.capabilitiesReady
    ? props.t('launchCapabilitiesUnknown')
    : !props.maaEndLaunchSupported
      ? props.t('nativeLaunchUnsupported')
      : ''
  return [description, limitation].filter(Boolean).join(' ')
})
const sourceOptions = computed(() => [
  {
    value: 'auto',
    label: props.t(usesMasLauncher.value ? 'launcherSourceAuto' : 'launcherSourceNative'),
  },
  { value: 'manual', label: props.t('launcherSourceManual') },
])
const sourceHint = computed(() =>
  !usesMasLauncher.value
    ? nativeLauncherHint.value
    : props.t(props.source === 'auto' ? 'launcherAutoHint' : 'launcherManualHint')
)
const refreshing = computed(() => usesMasLauncher.value && props.source === 'auto')
const pathPlaceholder = computed(() =>
  props.t(usesMasLauncher.value ? 'pickClientBeforeLauncher' : 'launcherSourceNative')
)
</script>

<template>
  <a-row :gutter="24">
    <a-col :xs="24" :md="12">
      <a-form-item :help="launchHint">
        <template #label>
          <FieldLabelWithHint :text="t('launchType')" :hint="t('launchTypeHint')" variant="form" />
        </template>
        <a-select
          :value="launchMode"
          :options="launchModeOptions"
          size="large"
          style="width: 100%"
          :disabled="disabled"
          :loading="capabilitiesLoading"
          @change="(next: string) => emit('changeLaunchMode', next)"
        />
      </a-form-item>
    </a-col>
    <a-col :xs="24" :md="12">
      <a-form-item
        :validate-status="canConfigureLauncher && error ? 'error' : undefined"
        :help="
          canConfigureLauncher && error ? error : !usesMasLauncher ? nativeLauncherHelp : undefined
        "
      >
        <template #label>
          <span class="maaend-form-label">{{ t('launcherPath') }}</span>
        </template>
        <a-space-compact v-if="usesMasLauncher || source === 'manual'" block size="large">
          <a-input
            :value="path"
            :title="path"
            :placeholder="pathPlaceholder"
            size="large"
            readonly
            :disabled="disabled || !canConfigureLauncher"
            :aria-label="t('launcherPath')"
          />
          <a-button
            :loading="detecting || saving"
            :disabled="
              disabled ||
              !canConfigureLauncher ||
              (usesMasLauncher && source === 'auto' && !canDetect)
            "
            size="large"
            @click="refreshing ? emit('refresh') : emit('selectFile')"
          >
            <template #icon>
              <ReloadOutlined v-if="refreshing" />
              <FolderOpenOutlined v-else />
            </template>
            {{ refreshing ? t('refreshLauncher') : t('changeLauncher') }}
          </a-button>
        </a-space-compact>
        <div class="maaend-launcher-source">
          <a-radio-group
            :value="source"
            :options="sourceOptions"
            :aria-label="t('launcherPathSource')"
            :disabled="disabled || detecting || !canConfigureLauncher"
            @change="
              (event: { target: { value: 'auto' | 'manual' } }) =>
                emit('changeSource', event.target.value)
            "
          />
          <a-tooltip :title="sourceHint">
            <QuestionCircleOutlined class="maaend-help-icon" tabindex="0" :aria-label="sourceHint" />
          </a-tooltip>
        </div>
      </a-form-item>
    </a-col>
  </a-row>
</template>

<style scoped>
.maaend-launcher-source {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 8px;
}

.maaend-help-icon {
  color: var(--ant-color-text-tertiary);
  font-size: 13px;
  cursor: help;
}
</style>
