<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { SwitchTile } from '@auto-mas/ui'
import type { ConfigValue } from '../../shared/fields'
import type { Option, OptionGroup } from '../../shared/options'

const props = defineProps<{
  label: string
  value?: ConfigValue
  options?: Option[]
  groups?: OptionGroup[]
  type?: 'checkbox' | 'text' | 'number' | 'password'
  placeholder?: string
  min?: number
  max?: number
  step?: number
  live?: boolean
  nullable?: boolean
  disabled?: boolean
  compact?: boolean
  error?: string
}>()
const emit = defineEmits<{ change: [value: ConfigValue] }>()

function toNumber(val: ConfigValue | undefined): number | null {
  if (typeof val === 'number' && !Number.isNaN(val)) return val
  if (typeof val === 'string' && val.trim() !== '') {
    const parsed = Number(val)
    return Number.isNaN(parsed) ? null : parsed
  }
  return null
}

const textDraft = ref(String(props.value ?? ''))
const numberDraft = ref<number | null>(toNumber(props.value))
const passwordDraft = ref('')

watch(
  () => props.value,
  next => {
    textDraft.value = String(next ?? '')
    numberDraft.value = toNumber(next)
  }
)

const hasUnknownOption = computed(
  () =>
    typeof props.value === 'string' &&
    props.value.length > 0 &&
    !!props.options &&
    !props.options.some(option => option.value === props.value)
)

const selectValue = computed(() =>
  typeof props.value === 'string' && props.value.length > 0 ? props.value : undefined
)

const multiValue = computed(() => (Array.isArray(props.value) ? (props.value as string[]) : []))

function commitText() {
  const next = props.nullable && !textDraft.value ? null : textDraft.value
  if (next === props.value) return
  emit('change', next)
}

const invalidNumber = computed(() => {
  const value = numberDraft.value
  return value === null || !Number.isFinite(value) ||
    (props.min !== undefined && value < props.min) ||
    (props.max !== undefined && value > props.max)
})
defineExpose({ invalidNumber })

function updateNumber(value: number | null) {
  numberDraft.value = value
  if (props.live) commitNumber()
}

function commitNumber() {
  if (invalidNumber.value || numberDraft.value === toNumber(props.value)) return
  emit('change', numberDraft.value)
}

function commitPassword() {
  if (!passwordDraft.value) return
  const next = passwordDraft.value
  passwordDraft.value = ''
  emit('change', next)
}

function handleSingleSelect(next: unknown) {
  if (typeof next !== 'string' || next === props.value) return
  emit('change', next)
}

function handleMultiSelect(next: unknown) {
  const values = Array.isArray(next) ? next.map(String) : []
  emit('change', values)
}
</script>

<template>
  <SwitchTile
    v-if="type === 'checkbox'"
    :title="label"
    :checked="value === true"
    :disabled="disabled"
    @update:checked="(checked: boolean) => emit('change', checked)"
  />
  <a-select
    v-else-if="compact"
    :aria-label="label"
    :mode="groups ? 'multiple' : undefined"
    :value="groups ? multiValue : selectValue"
    :options="
      groups ?? (hasUnknownOption
        ? [{ label: String(value), value: String(value), disabled: true }, ...(options ?? [])]
        : options)
    "
    :disabled="disabled"
    :placeholder="placeholder"
    :bordered="false"
    :show-search="Boolean(groups)"
    option-filter-prop="label"
    size="small"
    style="width: 100%"
    @change="groups ? handleMultiSelect($event) : handleSingleSelect($event)"
  />
  <a-form-item
    v-else
    :validate-status="error ? 'error' : undefined"
    :help="error"
  >
    <template #label>
      <span class="maaend-form-label">{{ label }}</span>
    </template>

    <a-select
      v-if="groups"
      mode="multiple"
      :value="multiValue"
      :placeholder="placeholder"
      :disabled="disabled"
      allow-clear
      show-search
      option-filter-prop="label"
      style="width: 100%"
      @change="handleMultiSelect"
    >
      <a-select-opt-group v-for="group in groups" :key="group.value" :label="group.label">
        <a-select-option
          v-for="option in group.options"
          :key="option.value"
          :value="option.value"
          :label="option.label"
        >
          {{ option.label }}
        </a-select-option>
      </a-select-opt-group>
    </a-select>

    <a-select
      v-else-if="options"
      :value="selectValue"
      :placeholder="placeholder"
      :disabled="disabled"
      style="width: 100%"
      @change="handleSingleSelect"
    >
      <a-select-option v-if="hasUnknownOption" :value="String(value)" disabled>
        {{ value }}
      </a-select-option>
      <a-select-option v-for="option in options" :key="option.value" :value="option.value">
        {{ option.label }}
      </a-select-option>
    </a-select>

    <a-input-number
      v-else-if="type === 'number'"
      :value="numberDraft"
      :min="live ? undefined : min"
      :max="live ? undefined : max"
      :status="live && invalidNumber ? 'error' : undefined"
      :aria-invalid="live && invalidNumber"
      @update:value="updateNumber"
      :step="step"
      :placeholder="placeholder"
      :disabled="disabled"
      style="width: 100%"
      @blur="commitNumber"
      @press-enter="commitNumber"
    />

    <a-input-password
      v-else-if="type === 'password'"
      v-model:value="passwordDraft"
      :placeholder="placeholder"
      :disabled="disabled"
      @blur="commitPassword"
      @press-enter="commitPassword"
    />

    <a-input
      v-else
      v-model:value="textDraft"
      :placeholder="placeholder"
      :disabled="disabled"
      allow-clear
      @blur="commitText"
      @press-enter="commitText"
    />
  </a-form-item>
</template>
