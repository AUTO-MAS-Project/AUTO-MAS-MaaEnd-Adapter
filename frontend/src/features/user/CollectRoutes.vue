<script setup lang="ts">
import { computed } from 'vue'
import { type ResourceOptions, type RouteGroup } from '../../shared/options'
import type { ConfigValue } from '../../shared/fields'

const props = defineProps<{
  task: Record<string, ConfigValue>
  resources?: ResourceOptions
  disabled: boolean
  t: (key: string, params?: Record<string, number>) => string
}>()
const emit = defineEmits<{ save: [field: string, value: ConfigValue] }>()
const resources = computed(() => props.resources)
const save = (field: string, value: ConfigValue) => emit('save', field, value)

function routeValues(group: RouteGroup) {
  return (
    (props.task[group.configKey] as string[] | null) ??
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

<style scoped>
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
