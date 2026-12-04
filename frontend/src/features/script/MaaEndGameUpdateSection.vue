<script setup lang="ts">
import { computed } from 'vue'
import { ThunderboltOutlined } from '@ant-design/icons-vue'
import { FieldLabelWithHint } from '@auto-mas/ui'
import { booleanOptions } from '../../shared/booleanOptions'

/**
 * 终末地客户端更新（托管页内卡片）。
 *
 * 对齐 v5.10.0-beta.1 `MaaEndGameUpdateSection.vue`：自动更新开关、更新时限，
 * 以及「检查更新」手动入口。launcherMode（走官方启动器）下不允许 MAS 代更新。
 */
const props = defineProps<{
  autoUpdate: boolean
  launcherMode: boolean
  hasPath: boolean
  running: boolean
  disabled: boolean
  t: (key: string) => string
}>()
/** 更新时限由父级持有，输入即改、失焦提交（清空时父级回填默认值）。 */
const timeLimit = defineModel<number | null>('timeLimit', { required: true })
const emit = defineEmits<{
  save: [key: 'IfAutoUpdate', value: boolean]
  timeoutBlur: []
  check: []
}>()
const autoUpdateOptions = computed(() => booleanOptions(props.t))
const autoUpdateHint = computed(() =>
  props.t(props.launcherMode ? 'autoUpdateLauncherHint' : 'autoUpdateHint')
)
</script>

<template>
  <a-row :gutter="24">
    <a-col :xs="24" :md="8">
      <a-form-item>
        <template #label>
          <FieldLabelWithHint :text="t('gameAutoUpdate')" :hint="autoUpdateHint" variant="form" />
        </template>
        <a-select
          :value="autoUpdate"
          :options="autoUpdateOptions"
          size="large"
          style="width: 100%"
          :disabled="disabled || launcherMode"
          @change="(next: boolean) => emit('save', 'IfAutoUpdate', next)"
        />
      </a-form-item>
    </a-col>
    <a-col :xs="24" :md="8">
      <a-form-item>
        <template #label>
          <FieldLabelWithHint
            :text="t('gameUpdateTimeLimit')"
            :hint="t('gameUpdateTimeLimitHint')"
            variant="form"
          />
        </template>
        <a-input-number
          v-model:value="timeLimit"
          :min="1"
          :max="9999"
          :precision="0"
          size="large"
          style="width: 100%"
          :disabled="disabled"
          @blur="emit('timeoutBlur')"
        />
      </a-form-item>
    </a-col>
    <a-col :xs="24" :md="8">
      <a-form-item>
        <template #label>{{ t('gameManualUpdate') }}</template>
        <a-tooltip :title="hasPath ? '' : t('pickClientPath')">
          <span class="maaend-inline-block">
            <a-button size="large" :disabled="!running && (disabled || !hasPath)" @click="emit('check')">
              <template #icon><ThunderboltOutlined /></template>
              {{ t(running ? 'viewUpdate' : 'checkUpdate') }}
            </a-button>
          </span>
        </a-tooltip>
      </a-form-item>
    </a-col>
  </a-row>
</template>

<style scoped>
.maaend-inline-block {
  display: inline-block;
}
</style>
