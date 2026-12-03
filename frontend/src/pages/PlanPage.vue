<script setup lang="ts">
import MaaEndPlanTable from '../features/plan/MaaEndPlanTable.vue'
import type { PluginPanelContext } from '@auto-mas/host'

defineProps<{ panel: PluginPanelContext }>()
</script>

<template>
  <MaaEndPlanTable :panel="panel" />
</template>
