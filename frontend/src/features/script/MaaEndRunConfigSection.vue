<script setup lang="ts">
import { computed, reactive, watch } from 'vue'
import {
  FieldLabelWithHint,
  ScriptHardTimeoutField,
  ScriptRunLimitField,
  SectionCard,
  SwitchTile,
} from '@auto-mas/ui'
import MaaEndErrorLogBundleField from './MaaEndErrorLogBundleField.vue'
import type { PluginPanelContext } from '@auto-mas/host'
import { readBool, readText } from '../../shared/fields'
import type { RunField } from '../../shared/contracts'

/**
 * 运行配置：总时限、超时/次数上限、账号切换、任务切换、每日次数与失败日志包。
 *
 * 对齐 v5.10.0-beta.1 `MaaEndRunConfigSection.vue` 的三列网格；
 * `ScriptExecutionSessionField` 已废弃（桌面分身改由队列派发），不再渲染。
 */
const props = defineProps<{
  hardTimeLimit: number
  runTimeLimit: number
  runTimesLimit: number
  proxyTimesLimit: number
  accountSwitchMethod: string
  taskTransitionMethod: string
  panel: PluginPanelContext
  cloudWeb: boolean
  disabled: boolean
  t: (key: string) => string
}>()
const emit = defineEmits<{
  save: [key: RunField, value: string | number | boolean]
  accountSwitch: [value: string]
  toggleLogBundle: [value: boolean]
  pickLogBundlePath: []
}>()

/** 数字字段的本地草稿：输入即改，失焦提交，避免每次按键都写盘。 */
const draft = reactive({
  hardTimeLimit: props.hardTimeLimit,
  runTimeLimit: props.runTimeLimit,
  runTimesLimit: props.runTimesLimit,
  proxyTimesLimit: props.proxyTimesLimit,
})
watch(
  () => [props.hardTimeLimit, props.runTimeLimit, props.runTimesLimit, props.proxyTimesLimit],
  ([hard, timeout, retry, daily]) => {
    draft.hardTimeLimit = hard
    draft.runTimeLimit = timeout
    draft.runTimesLimit = retry
    draft.proxyTimesLimit = daily
  }
)

const accountSwitchOptions = computed(() => [
  { label: props.t('accountSwitchMethodMas'), value: 'MAS' },
  { label: props.t('accountSwitchMethodMaaend'), value: 'MAAEND' },
])
const transitionOptions = computed(() => [
  { label: props.t('restartMaaendOnly'), value: 'NoAction' },
  { label: props.t('restartEndfield'), value: 'ExitGame' },
])

const replayHint = computed(() =>
  props.panel.groups.value.find(group => group.name === 'Run')?.hints.find(
    hint => hint.field === 'failure_replay_enabled'
  )
)
</script>

<template>
  <SectionCard variant="plain" :title="t('runConfiguration')">
    <div class="maaend-run-grid">
      <ScriptHardTimeoutField
        v-model:value="draft.hardTimeLimit"
        full-width
        @save="emit('save', 'HardTimeLimit', draft.hardTimeLimit)"
      />
      <a-form-item>
        <template #label>
          <FieldLabelWithHint
            :text="t('runTimeoutMinutes')"
            :hint="t('treatRunAsTimed')"
            variant="form"
          />
        </template>
        <a-input-number
          v-model:value="draft.runTimeLimit"
          :min="1"
          :max="9999"
          :precision="0"
          class="maaend-number-input"
          :disabled="disabled"
          @blur="emit('save', 'RunTimeLimit', draft.runTimeLimit)"
        />
      </a-form-item>
      <a-form-item>
        <template #label>
          <FieldLabelWithHint
            :text="t('retryLimit')"
            :hint="t('ifRunStillUnfinished')"
            variant="form"
          />
        </template>
        <a-input-number
          v-model:value="draft.runTimesLimit"
          :min="1"
          :max="9999"
          :precision="0"
          class="maaend-number-input"
          :disabled="disabled"
          @blur="emit('save', 'RunTimesLimit', draft.runTimesLimit)"
        />
      </a-form-item>

      <a-form-item v-if="!cloudWeb" :help="t('accountSwitch16x9Only')">
        <template #label>
          <FieldLabelWithHint
            :text="t('accountSwitchMethod')"
            :hint="t('chooseWhetherMasSwitches')"
            variant="form"
          />
        </template>
        <a-select
          :value="accountSwitchMethod"
          :options="accountSwitchOptions"
          style="width: 100%"
          :disabled="disabled"
          @change="(next: string) => emit('accountSwitch', next)"
        />
      </a-form-item>
      <a-form-item>
        <template #label>
          <FieldLabelWithHint
            :text="t('taskTransitionMethod')"
            :hint="t('taskTransitionHint')"
            variant="form"
          />
        </template>
        <a-select
          :value="taskTransitionMethod"
          :options="transitionOptions"
          style="width: 100%"
          :disabled="disabled"
          @change="(next: string) => emit('save', 'TaskTransitionMethod', next)"
        />
      </a-form-item>
      <ScriptRunLimitField
        v-model="draft.proxyTimesLimit"
        :disabled="disabled"
        kind="daily"
        :label="t('runsPerDay')"
        :hint="t('skipRunOnceThis')"
        enhanced
        @save="(next: number) => emit('save', 'ProxyTimesLimit', next)"
      />

      <MaaEndErrorLogBundleField
        :enabled="readBool(panel, 'Run', 'IfSaveLogBundle')"
        :path="readText(panel, 'Run', 'LogBundlePath')"
        :disabled="disabled"
        :t="t"
        @toggle="(next: boolean) => emit('toggleLogBundle', next)"
        @pick="emit('pickLogBundlePath')"
      />
    </div>
    <SwitchTile
      v-if="replayHint"
      :checked="readBool(panel, 'Run', 'failure_replay_enabled')"
      :title="panel.t('script.config.Run.failure_replay_enabled.label')"
      :description="panel.t('script.config.Run.failure_replay_enabled.tip')"
      :disabled="disabled || !replayHint.editable"
      @change="emit('save', 'failure_replay_enabled', $event)"
    />
  </SectionCard>
</template>

<style scoped>
.maaend-run-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px 24px;
}

.maaend-run-grid > * {
  min-width: 0;
}

.maaend-number-input {
  width: 100%;
}

@container (max-width: 900px) {
  .maaend-run-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@container (max-width: 560px) {
  .maaend-run-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
