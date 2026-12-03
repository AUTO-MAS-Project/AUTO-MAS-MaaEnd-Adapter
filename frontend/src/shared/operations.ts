import { computed, ref } from 'vue'
import type { PluginPanelContext } from '@auto-mas/host'

export function useOperationStatus(panel: PluginPanelContext) {
  const pending = ref(0)
  const working = computed(() => pending.value > 0)
  const disabled = computed(() => panel.locked.value || panel.busy.value || working.value)
  const error = ref('')
  const status = ref('')

  function report(cause: unknown) {
    error.value = cause instanceof Error ? cause.message : String(cause)
    panel.notify('error', error.value)
  }

  async function runOperation(operation: () => Promise<void>) {
    pending.value++
    error.value = ''
    status.value = ''
    try {
      await operation()
    } catch (cause) {
      report(cause)
    } finally {
      pending.value--
    }
  }

  return { working, disabled, error, status, report, runOperation }
}
