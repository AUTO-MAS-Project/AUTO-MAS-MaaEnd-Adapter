<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { DownOutlined } from '@ant-design/icons-vue'
import type { OptionGroup } from '../../shared/options'

const props = defineProps<{
  groups: OptionGroup[]
  value: string[]
  disabled: boolean
  compact?: boolean
  t: (key: string, params?: Record<string, number>) => string
}>()
const emit = defineEmits<{ change: [value: string[]] }>()
const open = ref(false)
const search = ref('')
const labels = computed(() => new Map(props.groups.flatMap(group =>
  group.options.map(option => [option.value, option.label] as const)
)))
const summary = computed(() => props.value.map(id => labels.value.get(id) ?? id).join(' · '))
const filtered = computed(() => {
  const query = search.value.trim().toLocaleLowerCase()
  return props.groups.map(group => ({
    ...group,
    options: group.options.filter(({ label, value }) =>
      [label, value].some(text => text.toLocaleLowerCase().includes(query))),
  })).filter(group => group.options.length)
})
function setOpen(next: boolean) {
  open.value = next && !props.disabled
  if (open.value) search.value = ''
}
watch(() => props.disabled, disabled => {
  if (disabled) open.value = false
})
function toggle(id: string, checked: boolean) {
  if (props.disabled) return
  emit('change', checked ? [...props.value, id] : props.value.filter(item => item !== id))
}
</script>

<template>
  <a-popover trigger="click" placement="bottomLeft" :open="open" @open-change="setOpen">
    <a-button :type="compact ? 'text' : 'default'" :size="compact ? 'small' : undefined"
      block class="trigger" :disabled="disabled" :title="summary">
      <span class="trigger-content">
        <span class="trigger-text">{{ summary || t('select') }}</span>
        <DownOutlined class="trigger-arrow" />
      </span>
    </a-button>
    <template #content>
      <div class="mas-plugin-root" data-plugin-id="maaend_adapter">
        <div class="picker" @keydown.esc="open = false">
          <a-input v-model:value="search" allow-clear :placeholder="t('searchWeapons')" :aria-label="t('searchWeapons')" />
          <div class="groups">
            <a-empty v-if="!filtered.length" />
            <section v-for="group in filtered" :key="group.value">
              <h4 class="maaend-sub-title">{{ group.label }}</h4>
              <div class="options">
                <a-checkbox v-for="option in group.options" :key="option.value"
                  :checked="value.includes(option.value)" @change="toggle(option.value, $event.target.checked)">
                  {{ option.label }}
                </a-checkbox>
              </div>
            </section>
          </div>
          <footer>
            <a-button type="text" :disabled="disabled || !value.length" @click="emit('change', [])">
              {{ t('clearRoutes') }}
            </a-button>
            <span>{{ t('weaponSelectedCount', { n: value.length }) }}</span>
            <a-button type="primary" @click="open = false">{{ t('confirmWeapons') }}</a-button>
          </footer>
        </div>
      </div>
    </template>
  </a-popover>
</template>

<style scoped>
.trigger .trigger-content, footer { display: flex; align-items: center; gap: 8px; }
.trigger-content { width: 100%; min-width: 0; }
.trigger-text { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; text-align: start; }
.trigger-arrow { flex: none; }
.picker { width: min(420px, 80vw); }
.groups { max-height: min(300px, 42vh); overflow: auto; margin-block: 12px; }
.options { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 14px; }
.options > * { margin-inline-start: 0; overflow-wrap: anywhere; }
footer { flex-wrap: wrap; border-top: 1px solid var(--ant-color-border-secondary); padding-top: 10px; }
footer > span { margin-inline-end: auto; }
</style>
