/**
 * 面板写回字段名（写路径）。
 *
 * `panel.saveConfig([{ group, field, value }])` 的 `field` 是后端字段名（`Game` / `Run` /
 * `Update` 分组上的 `ComponentHint.field`）。写成联合类型后拼错会在编译期报错；
 * `FieldOf` 再补一层分组与字段的配对，把 `Run` 的字段写进 `Game` 也会报错。
 *
 * 读路径的取值收敛见 `fields.ts`；宿主组件的 props 契约见 `contracts.ts`。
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
