<script setup lang="ts">
import { computed } from 'vue'
import { FieldLabelWithHint, SwitchTile } from '@auto-mas/ui'
import type { PluginPanelContext } from '@auto-mas/host'
import { choices, type ResourceOptions, type RouteGroup } from '../../shared/options'
import type { ConfigValue } from '../../shared/fields'

const props = defineProps<{
  panel: PluginPanelContext
  resources?: ResourceOptions
  disabled: boolean
  t: (key: string, params?: Record<string, number>) => string
}>()
const emit = defineEmits<{ save: [field: string, value: ConfigValue] }>()
const task = computed(() => props.panel.values.value.Task ?? {})
const resources = computed(() => props.resources)
const save = (field: string, value: ConfigValue) => emit('save', field, value)

function routeValues(group: RouteGroup) {
  return (
    (task.value[group.configKey] as string[] | null) ??
    (resources.value?.autoCollectGroups ?? [])
      .filter(item => item.configKey === group.configKey)
      .flatMap(item => item.defaultCases)
  )
}

function selectedRoutes(group: RouteGroup) {
  const values = routeValues(group)
  return group.options.map(option => option.value).filter(value => values.includes(value))
}

function saveRoutes(group: RouteGroup, selected: string[]) {
  const existing = new Set(group.options.map(option => option.value))
  const next = [
    ...new Set([...routeValues(group).filter(value => !existing.has(value)), ...selected]),
  ]
  return save(group.configKey, next)
}

function toggleRoute(group: RouteGroup, value: string, enabled: boolean) {
  const selected = selectedRoutes(group)
  return saveRoutes(group, enabled ? [...selected, value] : selected.filter(item => item !== value))
}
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
    <a-alert v-if="!resources?.autoCollectGroups.length" type="warning" show-icon :message="t('routesUnavailable')" />
    <a-collapse v-else>
      <a-collapse-panel
        v-for="group in resources.autoCollectGroups"
        :key="group.configKey + ':' + group.regionLabel + ':' + group.value"
      >
        <template #header>
          <span class="route-header">
            <strong>{{ [group.regionLabel, group.label].filter(Boolean).join(' · ') }}</strong>
            <span class="maaend-hint">
              {{ t('routeSelectedCount', { n: selectedRoutes(group).length, m: group.options.length }) }}
            </span>
          </span>
        </template>
        <template #extra>
          <span @click.stop @keydown.stop>
            <a-button type="link" size="small" :disabled="disabled"
              @click="saveRoutes(group, group.options.map(option => option.value))">
              {{ t('selectAllRoutes') }}
            </a-button>
            <a-button type="link" size="small" :disabled="disabled" @click="saveRoutes(group, [])">
              {{ t('clearRoutes') }}
            </a-button>
          </span>
        </template>
        <div class="routes">
          <a-checkbox
            v-for="option in group.options"
            :key="option.value"
            :checked="routeValues(group).includes(option.value)"
            :disabled="disabled"
            @change="toggleRoute(group, option.value, $event.target.checked)"
          >{{ option.label }}</a-checkbox>
        </div>
      </a-collapse-panel>
    </a-collapse>
  </template>
</template>

<style scoped>
.mode-field {
  width: 100%;
  max-width: 320px;
}
.route-header {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.routes {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 180px), 1fr));
  gap: 12px;
}
.routes > * { margin-inline-start: 0; }
</style>
