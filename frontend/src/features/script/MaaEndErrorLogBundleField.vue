<script setup lang="ts">
import { computed } from 'vue'
import { FolderOpenOutlined, QuestionCircleOutlined } from '@ant-design/icons-vue'

/**
 * 失败日志包目录：开关 + 只读路径 + 目录选择器。
 *
 * 对齐 v5.10.0-beta.1 `MaaEndErrorLogBundleField.vue`：留空使用后端默认目录
 * （MAS 目录下 debug/maaend），因此开启时无需先选目录。
 */
const props = defineProps<{
  enabled: boolean
  path: string
  disabled: boolean
  t: (key: string) => string
}>()
const emit = defineEmits<{
  toggle: [value: boolean]
  pick: []
}>()

const hint = computed(() => props.t('errorLogBundleHint'))
</script>

<template>
  <div class="maaend-error-log-bundle">
    <a-form-item>
      <template #label>
        <span class="maaend-form-label">
          {{ t('errorLogBundle') }}
          <a-tooltip :title="hint">
            <QuestionCircleOutlined class="maaend-help-icon" tabindex="0" :aria-label="hint" />
          </a-tooltip>
        </span>
      </template>
      <div class="maaend-bundle-controls">
        <a-switch
          :checked="enabled"
          :disabled="disabled"
          @change="(next: boolean) => emit('toggle', next)"
        />
        <a-space-compact block size="large" class="maaend-bundle-directory">
          <a-input
            :value="path"
            :placeholder="t('errorLogBundlePlaceholder')"
            :aria-label="t('errorLogBundleDir')"
            :disabled="disabled || !enabled"
            size="large"
            readonly
          />
          <a-button size="large" :disabled="disabled || !enabled" @click="emit('pick')">
            <template #icon><FolderOpenOutlined /></template>
            {{ t('pickFolder') }}
          </a-button>
        </a-space-compact>
      </div>
    </a-form-item>
  </div>
</template>

<style scoped>
.maaend-error-log-bundle {
  grid-column: 1 / -1;
  min-width: 0;
}

.maaend-bundle-controls {
  display: flex;
  align-items: center;
  gap: 16px;
}

.maaend-bundle-directory {
  flex: 1;
  min-width: 0;
}

.maaend-help-icon {
  color: var(--ant-color-text-tertiary);
  font-size: 13px;
  cursor: help;
}
</style>
