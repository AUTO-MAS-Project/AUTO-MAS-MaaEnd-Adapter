import { computed, ref, type ComputedRef } from 'vue'
import type {
  PluginPanelChange,
  PluginPanelConfig,
  PluginPanelContext,
  PluginPanelRequestResult,
  PluginPanelTarget,
  PluginPanelValue,
} from '@auto-mas/host'
import type { ResourceOptions } from './options'

/**
 * 递归配置值。`PluginPanelValue` 只描述标量，而计划表把 `Key` 保存成嵌套对象，
 * 因此这里保留递归形状（`ConfigField` / `SanityField` / `MaaEndPlanTable` 依赖它）。
 */
export type ConfigValue = PluginPanelValue | ConfigValue[] | { [key: string]: ConfigValue }
/** 单个分组：字段名 → 递归配置值。 */
type ConfigFields = { [field: string]: ConfigValue }
/**
 * 分组 → 字段的实时配置。分组名沿用宿主 `PluginPanelConfig`，
 * 字段值放宽为递归 `ConfigValue`，因为计划表把 `Key` 存成嵌套对象。
 */
type Config = { [group in keyof PluginPanelConfig]: ConfigFields }
export type Target = PluginPanelTarget
type Method = 'GET' | 'POST' | 'PUT'
/** 字段变更沿用宿主 `PluginPanelChange`，值放宽为递归 `ConfigValue`（如计划表 `Key`）。 */
type Change = Omit<PluginPanelChange, 'value'> & { value: ConfigValue }
type Reply<T> = PluginPanelRequestResult<T>

type ComponentHint = {
  field?: string
  secret?: boolean
  masked?: boolean
  editable?: boolean
  component?: string
  options?: Array<{ value: string; label?: string }>
}
type PanelGroup = { name: string; hints: ComponentHint[] }

/**
 * 宿主面板上下文。`groups` 是宿主 `ui.hints` 的投影（`docs/plugin/ui.md` 4.2
 * 与编辑器运行时均公开该成员，`panel-sdk.d.ts` 暂未声明），用于判断已配置密钥。
 */
export interface HostPluginPanelContext extends PluginPanelContext {
  readonly groups: ComputedRef<PanelGroup[]>
}

export function usePanel(host: HostPluginPanelContext) {
  const working = ref(false)
  const error = ref('')
  const status = ref('')
  let queue = Promise.resolve()
  let pending = 0

  const config = computed<Config>(() => host.values.value)
  const localeCode = computed(() => host.locale.value)
  const disabled = computed(() => host.locked.value || host.busy.value || working.value)
  const configuredSecrets = computed(() => {
    const secrets: string[] = []
    for (const group of host.groups.value) {
      const fields = config.value[group.name]
      for (const hint of group.hints) {
        if (hint.field && (hint.secret || hint.masked)) {
          if (hint.masked || fields?.[hint.field]) {
            secrets.push(`${group.name}.${hint.field}`)
          }
        }
      }
    }
    return secrets
  })

  function t(key: string, params: Record<string, string | number> = {}) {
    void localeCode.value
    const full = 'panel.' + key
    const translated = host.t(full, Object.keys(params).length ? params : undefined)
    return translated && translated !== full ? translated : key
  }
  function report(cause: unknown) {
    const message = cause instanceof Error ? cause.message : String(cause)
    error.value = message
    host.notify('error', message)
  }

  function announce(message: string, severity: 'success' | 'info' = 'success') {
    status.value = message
    host.notify(severity, message)
  }

  function run(operation: () => Promise<void>) {
    pending += 1
    working.value = true
    queue = queue.then(async () => {
      error.value = ''
      status.value = ''
      try {
        await operation()
      } catch (cause) {
        report(cause)
      } finally {
        pending -= 1
        working.value = pending > 0
      }
    })
    return queue
  }

  async function request<T>(method: Method, path: string, body?: unknown): Promise<T> {
    const { ok, status: httpStatus, data }: Reply<T> = await host.request<T>(method, path, body)
    if (!ok || (data?.code !== undefined && data.code !== 200)) {
      const message = data?.message || data?.detail
      throw new Error(typeof message === 'string' ? message : `HTTP ${httpStatus}`)
    }
    return data
  }

  function editor<T>(method: Method = 'GET', suffix = '', body?: unknown): Promise<T> {
    const active = host.target
    const path =
      active.kind === 'plan'
        ? `plan/${active.planId}`
        : active.userId
          ? `user/${active.scriptId}/${active.userId}`
          : `script/${active.scriptId}`
    return request<T>(method, `/editor/${path}${suffix}`, body)
  }

  async function save(changes: Change[]) {
    // 宿主 SDK 把变更值声明为标量联合；计划表的 `Key` 是嵌套对象，按 JSON 载荷原样透传。
    const result = await host.saveConfig(changes as PluginPanelChange[], 'commit')
    if (!result.ok) throw new Error(result.message || 'Save failed')
  }

  function saveField(group: string, field: string, value: ConfigValue) {
    return save([{ group, field, value }])
  }

  function value(group: string, field: string) {
    return config.value[group]?.[field]
  }

  function fieldError(group: string, field: string) {
    return host.fieldErrors.value[`${group}.${field}`]
  }

  async function pickPath(mode: 'file' | 'folder', defaultPath?: string) {
    const filters = mode === 'file' ? [{ name: 'EXE', extensions: ['exe'] }] : undefined
    return (await host.pickPath({ mode, defaultPath, filters })).path ?? null
  }

  async function confirm(message: string, danger = false) {
    return (await host.confirm({ message, danger })).confirmed
  }

  /** 宿主是否提供原生配置会话入口（旧宿主没有该成员）。 */
  const canStartNativeSession = computed(() => typeof host.startNativeSession === 'function')
  /** 宿主是否提供配置恢复弹窗（旧宿主没有该成员）。 */
  const canOpenRestoreModal = computed(() => typeof host.openRestoreModal === 'function')

  function startNativeSession() {
    return host.startNativeSession?.()
  }

  function openRestoreModal() {
    host.openRestoreModal?.()
  }

  return {
    host,
    config,
    configuredSecrets,
    canStartNativeSession,
    canOpenRestoreModal,
    startNativeSession,
    openRestoreModal,
    disabled,
    working,
    error,
    status,
    t,
    report,
    announce,
    request,
    editor,
    save,
    saveField,
    value,
    fieldError,
    pickPath,
    confirm,
    run,
    options: () =>
      host.target.kind === 'plan'
        ? editor<ResourceOptions>('GET', '/options')
        : request<ResourceOptions>('POST', '/maaend/options', { scriptId: host.target.scriptId }),
    detectLauncher: () => {
      if (host.target.kind === 'plan' || !host.target.scriptId) {
        throw new Error('Invalid script target')
      }
      return request<{ launcher_path: string }>(
        'GET',
        `/maaend/launcher-path?scriptId=${encodeURIComponent(host.target.scriptId)}`
      )
    },
  }
}

export type Panel = ReturnType<typeof usePanel>
