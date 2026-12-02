<script setup lang="ts">
import UserPanel from '../features/user/UserPanel.vue'
import type { HostPluginPanelContext } from '../shared/bridge'

defineProps<{ panel: HostPluginPanelContext }>()
</script>

<template>
  <UserPanel :panel="panel" />
</template>
