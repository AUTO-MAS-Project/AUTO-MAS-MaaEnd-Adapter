<script setup lang="ts">
import UserPanel from '../features/user/UserPanel.vue'
import type { PluginPanelContext } from '@auto-mas/host'

defineProps<{ panel: PluginPanelContext }>()
</script>

<template>
  <UserPanel :panel="panel" />
</template>
