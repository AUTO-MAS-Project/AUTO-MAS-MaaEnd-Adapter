/**
 * 构建期注入的宿主运行时声明。
 *
 * `build.mjs` 把 `vue` / `vue-i18n` / `ant-design-vue` / `@ant-design/icons-vue` /
 * `@auto-mas/ui` / `@auto-mas/blocks` / `vuedraggable` / `dayjs` 全部 external 到
 * `__AUTO_MAS_HOST__` 的对应成员上（IIFE 打包，实例由宿主页面注入），整包挂在
 * `__AUTO_MAS_PLUGIN_MODULE__`。
 *
 * 声明这两个全局便于对照 `build.mjs` 的 `globals` 映射，排查「某个依赖忘了 external」。
 */

declare var __AUTO_MAS_HOST__: {
  vue: typeof import('vue')
  vueI18n: typeof import('vue-i18n')
  antd: typeof import('ant-design-vue')
  icons: typeof import('@ant-design/icons-vue')
  /** 宿主 `@auto-mas/ui` 的导出集合（SectionCard / PathPickerField / …）。 */
  ui: Record<string, unknown>
  /** 宿主 `@auto-mas/blocks` 的导出集合（BasicInfoBlock / GameBindingBlock / …）。 */
  blocks: Record<string, unknown>
  vuedraggable: unknown
  dayjs: unknown
}

/** IIFE 打包后的模块全局名（`build.mjs` 的 `lib.name`）。 */
declare var __AUTO_MAS_PLUGIN_MODULE__: unknown
