/**
 * 面板与宿主契约的统一入口。
 *
 * 定义分散在两个文件，原因是它们的「真源」不同：
 * - `ui-types.d.ts`：宿主运行时注入的形状（`@auto-mas/ui` 的 props、后端字段名）；
 * - `ui-contracts.ts`：写路径的配对约束（`saveFieldOf`）。
 *
 * 组件只从这里导入，避免记两条路径。
 */
export type {
  FieldOf,
  GameField,
  InfoField,
  PathPickerFieldProps,
  ProgramUpdateSettingsEmits,
  ProgramUpdateSettingsProps,
  RunField,
  ScriptHardTimeoutFieldProps,
  ScriptRunLimitFieldProps,
  UpdateField,
} from './ui-types'
