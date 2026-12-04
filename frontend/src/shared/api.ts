import type { PluginPanelContext } from '@auto-mas/host'
import type { ResourceOptions } from './options'

type Method = 'GET' | 'POST' | 'PUT'

async function request<T>(panel: PluginPanelContext, method: Method, path: string, body?: unknown) {
  const { ok, status, data } = await panel.request<T>(method, path, body)
  if (!ok || (data?.code !== undefined && data.code !== 200)) {
    const message = data?.message || data?.detail
    throw new Error(typeof message === 'string' ? message : `HTTP ${status}`)
  }
  return data
}

export function editorRequest<T>(
  panel: PluginPanelContext, method: Method = 'GET', suffix = '', body?: unknown
) {
  const active = panel.target
  const path =
    active.kind === 'plan'
      ? `plan/${active.planId}`
      : active.userId
        ? `user/${active.scriptId}/${active.userId}`
        : `script/${active.scriptId}`
  return request<T>(panel, method, `/editor/${path}${suffix}`, body)
}

export function loadOptions(panel: PluginPanelContext) {
  return panel.target.kind === 'plan'
    ? editorRequest<ResourceOptions>(panel, 'GET', '/options')
    : request<ResourceOptions>(panel, 'POST', '/maaend/options', { scriptId: panel.target.scriptId })
}

export function detectLauncher(panel: PluginPanelContext) {
  if (panel.target.kind === 'plan' || !panel.target.scriptId) {
    throw new Error('Invalid script target')
  }
  return request<{ launcher_path: string }>(
    panel, 'GET', `/maaend/launcher-path?scriptId=${encodeURIComponent(panel.target.scriptId)}`
  )
}
