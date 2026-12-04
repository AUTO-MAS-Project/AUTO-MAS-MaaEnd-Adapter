<script setup lang="ts">
import { computed } from 'vue'
import { FieldLabelWithHint } from '@auto-mas/ui'

/**
 * 自动 HDR 下拉：启动时与关闭游戏时的恢复各用一处，仅文案与提示不同。
 *
 * 对齐 v5.10.0-beta.1 `MaaEndHDRField.vue`：整行布局 + 表单标签 + 字段说明。
 */
const props = defineProps<{
  value: string
  restore?: boolean
  disabled?: boolean
  t: (key: string) => string
}>()
const emit = defineEmits<{ change: [value: string] }>()

const label = computed(() => props.t(props.restore ? 'RestoreAutoHDR' : 'AutoHDR'))
const hint = computed(() => props.t(props.restore ? 'restoreAutoHDRHelp' : 'autoHDRHelp'))
const options = computed(() => [
  { value: 'Unchanged', label: props.t('Unchanged') },
  { value: 'Disable', label: props.t('Disable') },
  { value: 'Enable', label: props.t('Enable') },
])
</script>

<template>
  <a-row :gutter="24">
    <a-col :span="24">
      <a-form-item>
        <template #label>
          <FieldLabelWithHint :text="label" :hint="hint" variant="form" />
        </template>
        <a-select
          :value="value"
          :options="options"
          :disabled="disabled"
          size="large"
          style="width: 100%"
          @change="(next: string) => emit('change', next)"
        />
      </a-form-item>
    </a-col>
  </a-row>
</template>
