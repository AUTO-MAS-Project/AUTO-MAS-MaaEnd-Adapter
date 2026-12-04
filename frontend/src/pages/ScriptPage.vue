<script setup lang="ts">
import ScriptPanel from '../features/script/ScriptPanel.vue'
import type { PluginPanelContext } from '@auto-mas/host'

defineProps<{ panel: PluginPanelContext }>()
</script>

<template>
  <ScriptPanel :panel="panel" />
</template>
