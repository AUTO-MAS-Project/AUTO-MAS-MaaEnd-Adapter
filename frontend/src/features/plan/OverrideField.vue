<script setup lang="ts">
defineProps<{
  title: string
  overridden: boolean
  disabled: boolean
  t: (key: string) => string
}>()
const emit = defineEmits<{ toggle: [enabled: boolean] }>()
</script>

<template>
  <a-form-item class="override-item" :class="{ inherited: !overridden }">
    <template #label>
      <a-space wrap>
        <span>{{ title }}</span>
        <a-button size="small" :type="overridden ? 'primary' : 'default'" :aria-pressed="overridden"
          :disabled="disabled" @click="emit('toggle', !overridden)">
          {{ t(overridden ? 'planOverridden' : 'inheritAccount') }}
        </a-button>
      </a-space>
    </template>
    <a-form-item-rest v-if="overridden"><slot /></a-form-item-rest>
  </a-form-item>
</template>

<style scoped>
.override-item.ant-form-item { margin-bottom: 0; }
.override-item :deep(.ant-form-item-label > label) { height: auto; white-space: normal; }
.override-item.inherited :deep(.ant-form-item-control) { display: none; }
.override-item.inherited :deep(.ant-form-item-label) { padding-bottom: 0; }
</style>
