/**
 * 面板与宿主契约的**定义**（单一来源）。
 *
 * 两类形状在运行时才存在，源码里没有定义：
 *
 * - **宿主组件 props**：`env.d.ts` 把 `@auto-mas/ui` 的导出声明成 `AnyComponent`
 *   （运行时注入，插件不打包），TS 看不到形状。包装组件据此约束自己，
 *   避免 props 名与宿主实现漂移（`cdkHint`、`kind`、`pickLabel`）。
 * - **可写字段名**：`panel.saveConfig([{ group, field, value }])` 的 `field` 来自后端
 *   `ComponentHint.field`；`FieldOf` 把分组与字段配对，写错分组或拼错都会报错。
 *
 * 组件从 `contracts.ts` 导入（统一入口），不直接引用本文件。
 */

/** 托管 `Info` 分组里界面会写回的字段。 */
export type InfoField = 'Name' | 'Path'

/** 托管 `Game` 分组里界面会写回的字段。 */
export type GameField =
  | 'ControllerType'
  | 'LaunchMode'
  | 'Arguments'
  | 'WaitTime'
  | 'CloseOnFinish'
  | 'IfAutoUpdate'
  | 'UpdateTimeLimit'
  | 'SetResolution'
  | 'AutoHDR'
  | 'RestoreAutoHDR'
  | 'RestoreResolution'
  | 'RestoreDisplayType'
  | 'RestoreResolutionWidth'
  | 'RestoreResolutionHeight'

/** 托管 `Run` 分组里界面会写回的字段。 */
export type RunField =
  | 'HardTimeLimit'
  | 'RunTimeLimit'
  | 'RunTimesLimit'
  | 'ProxyTimesLimit'
  | 'AccountSwitchMethod'
  | 'TaskTransitionMethod'
  | 'IfSaveLogBundle'
  | 'failure_replay_enabled'
  | 'LogBundlePath'

/** 托管 `Update` 分组里界面会写回的字段。 */
export type UpdateField = 'TakeoverEnabled' | 'Channel' | 'PackageMode' | 'MirrorChyanCDK'

/** 分组 → 可写字段的映射。 */
export type FieldOf = {
  Info: InfoField
  Game: GameField
  Run: RunField
  Update: UpdateField
}

/** `ProgramUpdateSettings`：渠道 + 接管开关 + CDK，`#package-mode` 插槽放下载方式。 */
export interface ProgramUpdateSettingsProps {
  ready: boolean
  enabled: boolean
  channel: 'stable' | 'beta'
  cdk: string
  title: string
  hint: string
  cdkHint: string
}

export interface ProgramUpdateSettingsEmits {
  enabled: [value: boolean]
  channel: [value: 'stable' | 'beta']
  cdk: [value: string]
  saveCdk: []
}

/** `PathPickerField`：只读输入 + 选择按钮，`pick` 后由调用方写回字段。 */
export interface PathPickerFieldProps {
  mode: 'file' | 'folder'
  placeholder: string
  pickLabel: string
  disabled?: boolean
}

/** `ScriptRunLimitField`：`kind` 决定步进与下限（daily 允许 0 = 不限）。 */
export interface ScriptRunLimitFieldProps {
  kind: 'daily' | 'retry' | 'timeout'
  label: string
  hint: string
  enhanced?: boolean
  disabled?: boolean
}

/** `ScriptHardTimeoutField`：`fullWidth` 时独占一行。 */
export interface ScriptHardTimeoutFieldProps {
  fullWidth?: boolean
}
