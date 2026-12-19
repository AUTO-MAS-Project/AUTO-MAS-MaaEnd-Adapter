<script setup lang="ts">
import { computed } from 'vue'
import SanityField from '../user/SanityField.vue'
import TaskState from './TaskState.vue'
import { quickTasks, type PlanEvents, type PlanProps, type PlanRow } from './plan'

const props = defineProps<PlanProps>()
const emit = defineEmits<PlanEvents>()
const columns = computed(() => [
  { key: 'slot', title: props.t('planSlot'), width: 112, fixed: 'left' },
  { key: 'SanityTaskType', title: props.t('SanityTaskType'), width: 140 },
  { key: 'AutoEssenceMenu', title: props.t('AutoEssenceMenu'), width: 120 },
  { key: 'CurrentTask', title: props.t('planTarget'), width: 240 },
  { key: 'RewardsSetOption', title: props.t('RewardsSetOption'), width: 112 },
  { key: 'overrides', title: props.t('planOverrides'), width: 180 },
  { key: 'detail', title: props.t('planDetail'), width: 104, fixed: 'right', ellipsis: true },
].map(column => ({ ...column, align: 'center' })))
const rowClass = (row: PlanRow) => row.slot === props.currentSlot ? 'current-slot' : ''
</script>

<template>
  <a-table :columns="columns" :data-source="rows" row-key="slot" :row-class-name="rowClass"
    size="small" table-layout="fixed" :scroll="{ x: 1008 }" :pagination="false" bordered>
    <template #bodyCell="{ column, record }">
      <strong v-if="column.key === 'slot'">{{ record.label }}</strong>
      <a-popover v-else-if="column.key === 'overrides'" trigger="click" placement="bottomRight">
        <a-button size="small" type="text" :class="{ muted: !record.count }" :disabled="disabled">
          {{ record.count ? t('planCount', { n: record.count }) : t('inheritAccount') }}
        </a-button>
        <template #content>
          <div class="mas-plugin-root" data-plugin-id="maaend_adapter">
            <div class="maaend-section-stack">
              <div v-for="name in quickTasks" :key="name" class="quick-task">
                {{ t(name) }}
                <TaskState :value="record.overrides['If' + name]" :disabled="disabled" :t="t"
                  @change="emit('override', record.slot, { ['If' + name]: $event })" />
              </div>
              <a-button size="small"
                :disabled="disabled || !quickTasks.some(name => record.overrides['If' + name] != null)"
                @click="emit('override', record.slot, Object.fromEntries(quickTasks.map(name => ['If' + name, null])))">
                {{ t('inheritAll') }}
              </a-button>
            </div>
          </div>
        </template>
      </a-popover>
      <a-button v-else-if="column.key === 'detail'" type="link" size="small" class="detail-link"
        :title="t('planDetail')" @click="emit('open', record.slot)">
        {{ t('planDetail') }}
      </a-button>
      <SanityField v-else :field="column.key" :value="record.keyData" :resources="resources"
        :disabled="disabled" :t="t" compact
        @change="(field, value) => emit('editKey', record.slot, field, value)" />
    </template>
  </a-table>
</template>

<style scoped>
.quick-task { display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
.muted { color: var(--ant-color-text-tertiary); }
.detail-link { max-width: 100%; overflow: hidden; text-overflow: ellipsis; }
:deep(.current-slot > td.ant-table-cell) { background: var(--ant-color-primary-bg); }
:deep(.current-slot > td:first-child) { box-shadow: inset 3px 0 var(--ant-color-primary); color: var(--ant-color-primary); }
</style>
