<script setup lang="ts">
import { computed } from 'vue'
import { ProgramUpdateSettings, UpdatePackageMode } from '@auto-mas/ui'
import type { ProgramUpdateSettingsEmits, ProgramUpdateSettingsProps } from '../../shared/contracts'

/**
 * MaaEnd 程序更新（运行前接管）。
 *
 * 对齐 v5.10.0-beta.1 `MaaEndProgramUpdateSettings.vue`：更新渠道、接管开关、
 * 下载方式（`#package-mode` 插槽）与 Mirror 酱 CDK。CDK 校验状态（`#cdk-status`）
 * 依赖宿主专有接口 `/api/scripts/mirror-cdk`，插件面板不提供。
 */
const props = defineProps<
  Pick<
    ProgramUpdateSettingsProps,
    'ready' | 'enabled' | 'channel' | 'cdk' | 'title' | 'hint' | 'cdkHint'
  > & { packageMode: 'full' | 'incremental' }
>()
type Emits = ProgramUpdateSettingsEmits & { packageMode: [value: 'full' | 'incremental'] }
const emit = defineEmits<Emits>()

const mode = computed({
  get: () => props.packageMode,
  set: (value: 'full' | 'incremental') => emit('packageMode', value),
})
</script>

<template>
  <ProgramUpdateSettings
    :ready="ready"
    :enabled="enabled"
    :channel="channel"
    :cdk="cdk"
    :title="title"
    :hint="hint"
    :cdk-hint="cdkHint"
    @enabled="(next: boolean) => emit('enabled', next)"
    @channel="(next: 'stable' | 'beta') => emit('channel', next)"
    @cdk="(next: string) => emit('cdk', next)"
    @save-cdk="emit('saveCdk')"
  >
    <template #package-mode>
      <a-col :span="6">
        <UpdatePackageMode v-model="mode" :disabled="!ready || !enabled" />
      </a-col>
    </template>
  </ProgramUpdateSettings>
</template>
