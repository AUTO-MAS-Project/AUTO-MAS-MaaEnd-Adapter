import { computed, ref, type ComputedRef } from 'vue'
import locale from '../../src/auto_mas_maaend_adapter/i18n/zh-CN.json'
import type { ResourceOptions } from './options'

type Value = string | number | boolean | null
export type ConfigValue = Value | ConfigValue[] | { [key: string]: ConfigValue }
type Config = Record<string, Record<string, ConfigValue>>
export type Target = {
  kind: 'script' | 'setup' | 'user' | 'plan' | 'settings' | 'notification' | 'tools'
  scriptId: string | null
  userId: string | null
  planId: string | null
  day?: string
  configUid: string
}
type Method = 'GET' | 'POST' | 'PUT'
type Change = { group: string; field: string; value: ConfigValue }
type Reply<T> = {
  ok: boolean
  status: number
  data: T & { code?: number; message?: string; detail?: string }
}

export interface HostPluginPanelContext {
  readonly target: Target
  readonly surface: Target['kind']
  readonly locale: ComputedRef<string>
  readonly locked: ComputedRef<boolean>
  readonly busy: ComputedRef<boolean>
  readonly values: ComputedRef<Config>
  readonly fieldErrors: ComputedRef<Record<string, string>>
  readonly groups: ComputedRef<
    Array<{
      name: string
      hints: Array<{ field?: string; secret?: boolean; masked?: boolean; editable?: boolean }>
    }>
  >
  readonly configRevision: ComputedRef<number>
  t: (key: string, params?: Record<string, unknown>) => string
  request: (method: string, path: string, body?: unknown) => Promise<Reply<unknown>>
  saveConfig: (
    changes: Change[],
    phase?: 'draft' | 'commit'
  ) => Promise<{ ok: boolean; code?: string; message?: string }>
  pickPath: (options: {
    mode: 'file' | 'folder'
    title?: string
    defaultPath?: string
    filters?: Array<{ name: string; extensions: string[] }>
  }) => Promise<{ cancelled?: boolean; path?: string | null; ok?: boolean; code?: string }>
  confirm: (options: {
    title?: string
    message: string
    confirmText?: string
    cancelText?: string
    danger?: boolean
  }) => Promise<{ confirmed: boolean }>
  notify: (severity: 'info' | 'success' | 'warning' | 'error', message: string) => void
  onConfigReloaded: (listener: (revision: number) => void) => () => void
}

const prefix = 'plugins.maaend_adapter.'

export function usePanel(host: HostPluginPanelContext) {
  const working = ref(false)
  const error = ref('')
  const status = ref('')

  const config = computed<Config>(() => host.values.value ?? {})
  const localeCode = computed(() => host.locale.value)
  const disabled = computed(() => host.locked.value || host.busy.value || working.value)
  const configuredSecrets = computed(() => {
    const secrets: string[] = []
    for (const group of host.groups.value ?? []) {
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
    if (translated && translated !== full) return translated
    const fallback = (locale as Record<string, string>)[prefix + full] ?? key
    return fallback.replace(/\{(\w+)\}/g, (token, name) => String(params[name] ?? token))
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

  async function run(operation: () => Promise<void>) {
    if (working.value) return
    working.value = true
    error.value = ''
    status.value = ''
    try {
      await operation()
    } catch (cause) {
      report(cause)
    } finally {
      working.value = false
    }
  }

  async function request<T>(method: Method, path: string, body?: unknown): Promise<T> {
    const { ok, status: httpStatus, data } = (await host.request(method, path, body)) as Reply<T>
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
    const result = await host.saveConfig(changes, 'commit')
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

  return {
    host,
    config,
    configuredSecrets,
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
