/**
 * 面板字段读取收敛。
 *
 * 宿主的配置可能含有递归值（例如计划表的 `Key`），
 * 而表单控件只接受标量。读配置一律经过这里：缺失值、类型不符、非有限数都回退到
 * 调用方给的默认值，避免把 `undefined` 直接塞进 `a-input-number` / `a-select`
 * 造成空控件。
 *
 * 字段名的联合类型与写路径配对见 `contracts.ts`。
 */
import type {
  PluginPanelChange,
  PluginPanelContext,
  PluginPanelSaveResult,
  PluginPanelValue,
} from '@auto-mas/host'

export type ConfigValue = PluginPanelValue | ConfigValue[] | { [key: string]: ConfigValue }
type ConfigChange = Omit<PluginPanelChange, 'value'> & { value: ConfigValue }

export function panelChanges(changes: ConfigChange[]): PluginPanelChange[] {
  // 宿主接受 JSON 配置值。CUT SDK 的公开类型暂时只声明标量。
  return changes as PluginPanelChange[]
}

export function assertSaved(result: PluginPanelSaveResult) {
  if (!result.ok) throw new Error(result.message || 'Save failed')
}

export function translate(panel: PluginPanelContext, key: string, params?: Record<string, string | number>) {
  void panel.locale.value
  const full = `panel.${key}`
  const translated = panel.t(full, params)
  return translated && translated !== full ? translated : key
}

/** 读取某分组的文本值。 */
export function readText(panel: PluginPanelContext, group: string, field: string, fallback = ''): string {
  const raw: ConfigValue | undefined = panel.values.value[group]?.[field]
  return raw == null ? fallback : String(raw)
}

/** 读取某分组的数值；缺失、非数字或非有限值时回退。 */
export function readNumber(panel: PluginPanelContext, group: string, field: string, fallback: number): number {
  const raw: ConfigValue | undefined = panel.values.value[group]?.[field]
  if (typeof raw === 'number') return Number.isFinite(raw) ? raw : fallback
  if (typeof raw === 'string' && raw.trim() !== '') {
    const parsed = Number(raw)
    return Number.isFinite(parsed) ? parsed : fallback
  }
  return fallback
}

/** 读取某分组的布尔值；只有显式 `true` 才算开启（后端默认值多为 false）。 */
export function readBool(panel: PluginPanelContext, group: string, field: string): boolean {
  return panel.values.value[group]?.[field] === true
}
