<script setup lang="ts">
import { computed } from 'vue'
import { CalendarOutlined, SettingOutlined } from '@ant-design/icons-vue'
import { SectionCard } from '@auto-mas/ui'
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
  canConfigure: (name: string) => boolean
  t: (key: string) => string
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
const sanityPlanMode = computed(() => sanityMode.value !== 'Fixed')
const essencePlanMode = computed(() => !['Fixed', 'Native'].includes(essenceMode.value))
const sanityPlan = computed(() => props.context.plans[sanityMode.value])
const essencePlan = computed(() => props.context.plans[essenceMode.value])

const strategyOptions = computed(() => [
  { label: props.t('sanityStrategyInventory'), value: 'Inventory' },
  { label: props.t('sanityStrategyMas'), value: 'MAS' },
  { label: props.t('sanityStrategyNative'), value: 'Native' },
])

function modeOptions(field: ModeField) {
  const hint = props.panel.groups.value
    .find(group => group.name === 'info')
    ?.hints.find(item => 'field' in item && item.field === field)
  const options = hint && 'options' in hint && Array.isArray(hint.options) ? hint.options : undefined
  return options?.map(({ value, label }: { value: string; label?: string }) => ({
    value,
    label: label ?? props.t(value),
  })) ?? choices(field === 'sanity_mode' ? ['Fixed'] : ['Fixed', 'Native'], props.t)
}

function openPlan(planId: string) {
  window.location.hash = `#/plans?planId=${encodeURIComponent(planId)}`
}

const nativeLoading = computed(() => props.panel.nativeSessionLoading?.value)
const nativeDisabled = computed(() => props.disabled || props.panel.nativeSessionActive?.value)
</script>

<template>
  <div class="maaend-section-stack">
    <SectionCard v-if="canConfigure('ProtocolSpace')" variant="plain" :title="t('ProtocolSpace')">
      <div class="sanity-task-toggle" :class="{ 'sanity-task-enabled': task.IfProtocolSpace }">
        <span>{{ t('enableProtocolSpace') }}</span>
        <a-switch
          :checked="task.IfProtocolSpace === true"
          :disabled="disabled"
          :aria-label="t('enableProtocolSpace')"
          @change="(next: boolean) => emit('save', 'IfProtocolSpace', next)"
        />
      </div>

      <template v-if="task.IfProtocolSpace">
        <a-form-item :label="t('sanityStrategy')">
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

        <template v-if="strategy === 'Inventory'">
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

        <template v-else-if="strategy === 'MAS'">
          <a-row :gutter="24">
            <a-col :xs="24" :sm="12">
              <a-form-item :label="t('sanityMode')">
                <a-select
                  :value="sanityMode"
                  :options="modeOptions('sanity_mode')"
                  :disabled="disabled"
                  @change="(next: string) => emit('saveInfo', 'sanity_mode', next)"
                />
              </a-form-item>
            </a-col>
            <template v-if="!sanityPlanMode || (sanityPlan?.key && sanityPlan.key.SanityTaskType !== 'Essence')">
              <a-col
                v-for="field in ['SanityTaskType', 'CurrentTask', 'RewardsSetOption'] as const"
                :key="field"
                :xs="24"
                :sm="12"
              >
                <SanityField
                  :field="field"
                  :value="sanityPlan?.key ?? task"
                  :resources="resources"
                  mode="protocol"
                  :read-only="sanityPlanMode"
                  :disabled="disabled"
                  :t="t"
                  @change="(key, next) => emit('saveProtocol', key, next)"
                />
              </a-col>
            </template>
          </a-row>
          <a-alert v-if="sanityPlan?.key?.SanityTaskType === 'Essence'" type="info" show-icon :message="t('protocolSpaceEssenceDay')" />
          <a-button v-if="sanityPlanMode" type="link" @click="openPlan(sanityMode)">
            <template #icon><CalendarOutlined /></template>{{ t('goPlan') }}
          </a-button>
        </template>

        <a-space v-else direction="vertical" size="middle" class="native-settings">
          <a-alert type="info" show-icon :message="t('nativeHint')" />
          <a-button
            :disabled="nativeDisabled"
            :loading="nativeLoading"
            @click="panel.startNativeSession?.()"
          >
            <template #icon><SettingOutlined /></template>{{ t('configureNative') }}
          </a-button>
        </a-space>
      </template>
    </SectionCard>

    <SectionCard v-if="canConfigure('AutoEssence')" variant="plain" :title="t('AutoEssence')">
      <template #actions>
        <a-switch
          :aria-label="t('AutoEssence')"
          :checked="task.IfAutoEssence === true"
          :disabled="disabled"
          @change="(next: boolean) => emit('save', 'IfAutoEssence', next)"
        />
      </template>
      <template v-if="task.IfAutoEssence">
        <a-row :gutter="24">
          <a-col :xs="24" :sm="12">
            <a-form-item :label="t('essenceConfigMode')">
              <a-select
                :value="essenceMode"
                :options="modeOptions('auto_essence_mode')"
                :disabled="disabled"
                @change="(next: string) => emit('saveInfo', 'auto_essence_mode', next)"
              />
            </a-form-item>
          </a-col>
          <template v-if="essenceMode === 'Fixed' || essencePlan?.key?.SanityTaskType === 'Essence'">
            <a-col v-for="field in ['AutoEssenceMenu', 'CurrentTask'] as const" :key="field" :xs="24" :sm="12">
              <SanityField
                :field="field"
                :value="essencePlan?.key ?? task"
                :resources="resources"
                mode="essence"
                :read-only="essencePlanMode"
                :disabled="disabled"
                :t="t"
                @change="(key, next) => emit('save', key, next)"
              />
            </a-col>
          </template>
        </a-row>

        <a-button
          v-if="essenceMode === 'Native'"
          :disabled="nativeDisabled"
          :loading="nativeLoading"
          @click="panel.startNativeSession?.()"
        >
          <template #icon><SettingOutlined /></template>{{ t('configureNative') }}
        </a-button>
        <a-alert
          v-else-if="essencePlan?.key && essencePlan.key.SanityTaskType !== 'Essence'"
          type="info"
          show-icon
          :message="t('noEssenceToday')"
        />
        <a-button v-if="essencePlanMode" type="link" @click="openPlan(essenceMode)">
          <template #icon><CalendarOutlined /></template>{{ t('goPlan') }}
        </a-button>
      </template>
    </SectionCard>
  </div>
</template>

<style scoped>
.sanity-task-toggle {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
}
.sanity-task-enabled {
  margin-bottom: 16px;
}
.strategy-options {
  display: flex;
  flex-wrap: wrap;
}
.native-settings {
  width: 100%;
}
</style>
