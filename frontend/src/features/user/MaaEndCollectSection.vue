<script setup lang="ts">
import CollectRoutes from './CollectRoutes.vue'
import { computed } from 'vue'
import { FieldLabelWithHint, SwitchTile } from '@auto-mas/ui'
import type { PluginPanelContext } from '@auto-mas/host'
import { choices, type ResourceOptions } from '../../shared/options'
import type { ConfigValue } from '../../shared/fields'

const props = defineProps<{
  panel: PluginPanelContext
  resources?: ResourceOptions
  disabled: boolean
  t: (key: string, params?: Record<string, number>) => string
}>()
const emit = defineEmits<{ save: [field: string, value: ConfigValue] }>()
const task = computed(() => props.panel.values.value.Task ?? {})
const save = (field: string, value: ConfigValue) => emit('save', field, value)
</script>

<template>
  <SwitchTile
    :title="t('AutoCollect')"
    :description="t('fixedOnce') + ' · ' + t('collectInventoryHint')"
    :checked="task.IfAutoCollect === true"
    :disabled="disabled"
    @update:checked="save('IfAutoCollect', $event)"
  />
  <template v-if="task.IfAutoCollect">
    <a-form-item class="mode-field">
      <template #label>
        <FieldLabelWithHint
          :text="t('AutoCollectMode')"
          :hint="t(task.AutoCollectMode === 'Concentrated' ? 'collectConcentratedHint' : 'collectDistributedHint')"
          variant="form"
        />
      </template>
      <a-select
        :options="choices(['Distributed', 'Concentrated'], t)"
        :value="task.AutoCollectMode"
        :disabled="disabled"
        @change="(next: string) => save('AutoCollectMode', next)"
      />
    </a-form-item>
    <CollectRoutes :task="task" :resources="resources" :disabled="disabled" :t="t" @save="save" />
  </template>
</template>

<style scoped>
.mode-field {
  width: 100%;
  max-width: 320px;
}
</style>
