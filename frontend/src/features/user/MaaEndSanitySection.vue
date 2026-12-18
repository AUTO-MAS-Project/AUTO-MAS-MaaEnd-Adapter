<script setup lang="ts">
import { computed } from 'vue'
import { CalendarOutlined, SettingOutlined } from '@ant-design/icons-vue'
import { SwitchTile } from '@auto-mas/ui'
import EssenceWeaponPicker from './EssenceWeaponPicker.vue'
import InventoryFields from './InventoryFields.vue'
import SanityField from './SanityField.vue'
import type { PluginPanelContext } from '@auto-mas/host'
import type { ConfigValue } from '../../shared/fields'
import { choices, type ResourceOptions } from '../../shared/options'
import type { UserContext } from '../../shared/types'

const props = defineProps<{
  panel: PluginPanelContext
  context: UserContext
  resources?: ResourceOptions
  disabled: boolean
  protocol: boolean
  t: (key: string, params?: Record<string, number>) => string
}>()
type ModeField = 'sanity_mode' | 'auto_essence_mode'
const emit = defineEmits<{
  save: [field: string, value: ConfigValue]
  saveProtocol: [field: string, value: ConfigValue]
  saveInfo: [field: ModeField | 'sanity_strategy', value: string]
  reload: []
}>()

const task = computed(() => props.panel.values.value.Task ?? {})
const info = computed(() => props.panel.values.value.info ?? {})
const strategy = computed(() => info.value.sanity_strategy ?? props.context.sanityStrategy)
const sanityMode = computed(() => String(info.value.sanity_mode ?? props.context.sanityMode))
const essenceMode = computed(() => String(info.value.auto_essence_mode ?? props.context.essenceMode))
const name = computed(() => props.protocol ? 'ProtocolSpace' : 'AutoEssence')
const mode = computed(() => props.protocol ? sanityMode.value : essenceMode.value)
const modeField = computed(() => props.protocol ? 'sanity_mode' : 'auto_essence_mode')
const plan = computed(() => props.context.plans[mode.value])
const native = computed(() => props.protocol ? strategy.value === 'Native' : mode.value === 'Native')
const fields = computed(() => props.protocol
  ? ['SanityTaskType', 'CurrentTask', 'RewardsSetOption'] as const
  : ['AutoEssenceMenu', 'CurrentTask'] as const)
function change(field: string, value: ConfigValue) {
  if (props.protocol) emit('saveProtocol', field, value)
  else emit('save', field, value)
}

const strategyOptions = computed(() => [
  { label: props.t('sanityStrategyInventory'), value: 'Inventory' },
  { label: props.t('sanityStrategyMas'), value: 'MAS' },
  { label: props.t('sanityStrategyNative'), value: 'Native' },
])

function modeOptions(field: ModeField) {
  const hint = props.panel.groups.value
    .find(group => group.name === 'info')
    ?.hints.find(item => 'field' in item && item.field === field)
  const options = hint?.options
  return options?.map(({ value, label }) => ({
    value: String(value),
    label: label ?? props.t(String(value)),
  })) ?? choices(field === 'sanity_mode' ? ['Fixed'] : ['Fixed', 'Native'], props.t)
}

function openPlan(planId: string) {
  window.location.hash = `#/plans?planId=${encodeURIComponent(planId)}`
}

const nativeLoading = computed(() => props.panel.nativeSessionLoading?.value)
const nativeDisabled = computed(() => props.disabled || props.panel.nativeSessionActive?.value)
</script>

<template>
  <SwitchTile
    :title="t(name)"
    :description="t(protocol ? 'protocolHint' : 'essenceHint')"
    :checked="task['If' + name] === true"
    :disabled="disabled"
    @update:checked="emit('save', 'If' + name, $event)"
  />
  <template v-if="task['If' + name]">
    <a-form-item v-if="protocol" :label="t('sanityStrategy')">
      <a-radio-group
        :value="strategy"
        :disabled="disabled"
        class="strategy-options"
        @change="emit('saveInfo', 'sanity_strategy', $event.target.value)"
      >
        <a-radio-button v-for="option in strategyOptions" :key="option.value" :value="option.value">
          {{ option.label }}
        </a-radio-button>
      </a-radio-group>
    </a-form-item>

    <template v-if="protocol && strategy === 'Inventory'">
      <InventoryFields
        v-if="resources?.inventory"
        :panel="panel"
        :inventory="resources.inventory"
        :defaults="context.inventoryDefaults"
        :disabled="disabled"
        @change="(field, next) => emit('save', field, next)"
      />
      <a-alert v-else type="warning" show-icon :message="t('inventoryUnavailable')">
        <template #action>
          <a-button :disabled="disabled" @click="emit('reload')">{{ t('refresh') }}</a-button>
        </template>
      </a-alert>
    </template>

    <template v-else>
      <div v-if="!protocol || strategy === 'MAS'" class="fields">
        <a-form-item :label="t(protocol ? 'sanityMode' : 'essenceConfigMode')">
          <a-select
            :value="mode"
            :options="modeOptions(modeField)"
            :disabled="disabled"
            @change="(next: string) => emit('saveInfo', modeField, next)"
          />
        </a-form-item>
        <template v-if="mode === 'Fixed'">
          <SanityField
            v-for="field in fields"
            :key="field"
            :field="field"
            :value="task"
            :resources="resources"
            :mode="protocol ? 'protocol' : 'essence'"
            :disabled="disabled"
            :t="t"
            @change="change"
          >
            <template #weapons="{ groups, weapons }">
              <a-form-item :label="t('AutoEssenceTargetWeapons')">
                <EssenceWeaponPicker
                  :groups="groups"
                  :value="weapons"
                  :disabled="disabled || !resources"
                  :t="t"
                  @change="change('AutoEssenceTargetWeapons', $event)"
                />
              </a-form-item>
            </template>
          </SanityField>
        </template>
      </div>
      <div v-if="native" class="line">
        <span class="maaend-hint">{{ t('nativeHint') }}</span>
        <a-button :disabled="nativeDisabled" :loading="nativeLoading" @click="panel.startNativeSession?.()">
          <template #icon><SettingOutlined /></template>{{ t('configureNative') }}
        </a-button>
      </div>
      <template v-else-if="mode !== 'Fixed'">
        <a-alert v-if="!plan?.key" type="warning" show-icon :message="t('missingPlan')" />
        <section v-else class="summary">
          <div class="line">
            <strong>{{ t('activePlan') }} · {{ plan.name }}</strong>
            <a-button size="small" @click="openPlan(mode)">
              <template #icon><CalendarOutlined /></template>{{ t('goPlan') }}
            </a-button>
          </div>
          <p v-if="protocol === (plan.key.SanityTaskType === 'Essence')" class="maaend-hint">
            {{ t(protocol ? 'protocolSpaceEssenceDay' : 'noEssenceToday') }}
          </p>
          <div v-else class="details">
            <SanityField v-for="field in fields" :key="field" :field="field" read-only
              :value="plan.key" :resources="resources" :mode="protocol ? 'protocol' : 'essence'" :t="t" />
          </div>
        </section>
      </template>
    </template>
  </template>
</template>

<style scoped>
.strategy-options, .line, .details {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
}
.line { justify-content: space-between; gap: 8px; }
.fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); column-gap: 16px; }
.summary {
  padding: 14px;
  border-radius: 8px;
  background: var(--ant-color-fill-quaternary);
  overflow-wrap: anywhere;
}
.summary > :last-child { margin-top: 10px; }
.details { gap: 8px; }
.details > :deep(span) {
  max-width: 100%;
  padding: 2px 10px;
  border: 1px solid var(--ant-color-border-secondary);
  border-radius: 10px;
  background: var(--ant-color-bg-container);
  color: var(--ant-color-text);
}
@container (max-width: 460px) {
  .fields { grid-template-columns: minmax(0, 1fr); }
}
</style>
