<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { SwitchTile } from '@auto-mas/ui'
import type { ConfigValue, Panel } from './bridge'
import ConfigField from './ConfigField.vue'
import { INVENTORY_CATEGORIES, inventoryCategoryFor } from './inventoryCategories'
import {
  INVENTORY_TARGET_MAX,
  isInventoryTargetActive,
  readInventoryTargets,
} from './inventoryPlan'
import type { ResourceOptions } from './options'

const props = defineProps<{
  panel: Panel
  inventory: NonNullable<ResourceOptions['inventory']>
  defaults: Record<string, string>
  disabled?: boolean
}>()
const emit = defineEmits<{ change: [field: string, value: ConfigValue] }>()
const { t, value } = props.panel
const overrides = computed(() => readInventoryTargets(value('Task', 'SupplyPlanLimits') as string))
const targets = computed(() => ({ ...props.defaults, ...overrides.value }))
const unknown = computed(() =>
  Object.keys(overrides.value ?? {}).filter(
    key => !props.inventory.inputs.some(item => item.value === key)
  )
)
const search = ref('')
const plannedOnly = ref(false)
const groups = computed(() =>
  INVENTORY_CATEGORIES.map(({ key }) => ({
    key,
    inputs: props.inventory.inputs.filter(
      item =>
        inventoryCategoryFor(item.value) === key &&
        item.label.toLocaleLowerCase().includes(search.value.trim().toLocaleLowerCase()) &&
        (!plannedOnly.value || isInventoryTargetActive(targets.value[item.value]))
    ),
  })).filter(group => group.inputs.length)
)

const activeKeys = ref<string[]>([])
watch(
  [groups, search],
  ([nextGroups, query]) => {
    if (query.trim()) {
      activeKeys.value = nextGroups.map(group => group.key)
    } else if (!activeKeys.value.length && nextGroups.length) {
      activeKeys.value = [nextGroups[0].key]
    }
  },
  { immediate: true }
)

function setTarget(key: string, quantity: ConfigValue) {
  emit(
    'change',
    'SupplyPlanLimits',
    JSON.stringify({ ...overrides.value, [key]: String(quantity) })
  )
}

async function repair() {
  if (!(await props.panel.confirm(t('repairTargetsConfirm'), true))) return
  const known = Object.fromEntries(
    Object.entries(overrides.value ?? {}).filter(([name]) => !unknown.value.includes(name))
  )
  emit('change', 'SupplyPlanLimits', JSON.stringify(known))
}
</script>

<template>
  <div class="maaend-section-stack">
    <p v-if="inventory.description" class="maaend-hint">{{ inventory.description }}</p>

    <a-row :gutter="24" align="middle">
      <a-col :xs="24" :md="12">
        <ConfigField
          :label="t('ProtocolSpaceObtainModeClaim')"
          :options="inventory.claimModes"
          :value="value('Task', 'ProtocolSpaceObtainModeClaim')"
          :disabled="disabled"
          @change="emit('change', 'ProtocolSpaceObtainModeClaim', $event)"
        />
      </a-col>
      <a-col :xs="24" :md="12">
        <ConfigField
          :label="t('IfAutoUseSpMedication')"
          type="checkbox"
          :value="value('Task', 'IfAutoUseSpMedication')"
          :disabled="disabled"
          @change="emit('change', 'IfAutoUseSpMedication', $event)"
        />
      </a-col>
    </a-row>

    <a-alert
      v-if="overrides === null || unknown.length"
      type="warning"
      show-icon
      :message="
        overrides === null ? t('invalidTargets') : `${t('unknownTargets')} ${unknown.join(', ')}`
      "
    >
      <template #action>
        <a-button size="small" danger :disabled="disabled" @click="repair">
          {{ t('repairTargets') }}
        </a-button>
      </template>
    </a-alert>

    <a-row :gutter="24" align="middle">
      <a-col :xs="24" :md="12">
        <a-form-item>
          <template #label>
            <span class="maaend-form-label">{{ t('searchMaterials') }}</span>
          </template>
          <a-input
            v-model:value="search"
            size="large"
            :disabled="disabled"
            allow-clear
          />
        </a-form-item>
      </a-col>
      <a-col :xs="24" :md="12">
        <SwitchTile
          :title="t('plannedOnly')"
          :checked="plannedOnly"
          :disabled="disabled"
          @change="(checked: boolean) => (plannedOnly = checked)"
        />
      </a-col>
    </a-row>

    <a-collapse v-if="groups.length" v-model:activeKey="activeKeys">
      <a-collapse-panel v-for="group in groups" :key="group.key" :header="t(group.key)">
        <a-row :gutter="24">
          <a-col v-for="item in group.inputs" :key="item.value" :xs="24" :md="12" :lg="8">
            <ConfigField
              :label="item.label"
              type="number"
              :min="0"
              :max="Number(INVENTORY_TARGET_MAX)"
              :value="targets[item.value] ?? '0'"
              :disabled="disabled || overrides === null"
              @change="setTarget(item.value, $event)"
            />
          </a-col>
        </a-row>
      </a-collapse-panel>
    </a-collapse>
  </div>
</template>
