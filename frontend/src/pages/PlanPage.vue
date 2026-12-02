<script setup lang="ts">
import MaaEndPlanTable from '../features/plan/MaaEndPlanTable.vue'
import type { HostPluginPanelContext } from '../shared/bridge'

defineProps<{ panel: HostPluginPanelContext }>()
</script>

<template>
  <MaaEndPlanTable :panel="panel" />
</template>
