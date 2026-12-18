<script setup lang="ts">
import type { ConfigValue } from '../../shared/fields'

defineProps<{ value?: ConfigValue; disabled: boolean; t: (key: string) => string }>()
const emit = defineEmits<{ change: [value: boolean | null] }>()
</script>

<template>
  <a-radio-group class="task-state" size="small" button-style="solid" :disabled="disabled" :value="value ?? 'inherit'"
    @change="emit('change', $event.target.value === 'inherit' ? null : $event.target.value)">
    <a-radio-button class="inherit" value="inherit">{{ t('inherit') }}</a-radio-button>
    <a-radio-button :value="true">{{ t('planEnable') }}</a-radio-button>
    <a-radio-button class="skip" :value="false">{{ t('planSkip') }}</a-radio-button>
  </a-radio-group>
</template>

<style scoped>
.task-state .inherit.ant-radio-button-wrapper-checked:not(.ant-radio-button-wrapper-disabled) {
  background: var(--ant-color-fill-secondary);
  border-color: var(--ant-color-border);
  color: var(--ant-color-text-secondary);
}
.task-state .skip.ant-radio-button-wrapper-checked:not(.ant-radio-button-wrapper-disabled) {
  background: var(--ant-color-warning-bg);
  border-color: var(--ant-color-warning-border, var(--ant-color-warning));
  color: var(--ant-color-warning-text, var(--ant-color-warning));
}
.task-state .skip.ant-radio-button-wrapper-checked:not(.ant-radio-button-wrapper-disabled)::before {
  background: var(--ant-color-warning-border, var(--ant-color-warning));
}
</style>
