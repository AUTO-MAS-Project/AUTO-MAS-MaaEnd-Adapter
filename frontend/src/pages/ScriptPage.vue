<script setup lang="ts">
import ScriptPanel from '../features/script/ScriptPanel.vue'
import type { HostPluginPanelContext } from '../shared/bridge'

defineProps<{ panel: HostPluginPanelContext }>()
</script>

<template>
  <ScriptPanel :panel="panel" />
</template>
