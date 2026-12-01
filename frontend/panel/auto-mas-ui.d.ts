declare module '@auto-mas/ui' {
  import type { Component, CSSProperties, DefineComponent } from 'vue'

  export const SectionCard: DefineComponent<{
    title?: string
    subtitle?: string
    icon?: Component
    variant?: 'card' | 'plain' | 'sub'
    density?: 'default' | 'compact'
    collapsible?: boolean
    collapsed?: boolean
    anchorId?: string
  }>

  export const SwitchTile: DefineComponent<{
    title: string
    description?: string
    icon?: Component
    variant?: 'tile' | 'card'
    checked: boolean
    disabled?: boolean
    loading?: boolean
  }>

  export const SettingRow: DefineComponent<{
    label?: string
    hint?: string
    description?: string
    stacked?: boolean
    child?: boolean
    disabled?: boolean
    disabledReason?: string
    error?: string
  }>

  export const ConfirmActionButton: DefineComponent<{
    risk?: 'low' | 'high'
    tone?: 'info' | 'warning' | 'danger'
    title: string
    description?: string
    okText?: string
    cancelText?: string
    overlayStyle?: CSSProperties
    danger?: boolean
    type?: 'primary' | 'ghost' | 'dashed' | 'link' | 'text' | 'default'
    size?: 'large' | 'middle' | 'small'
    disabled?: boolean
    loading?: boolean
    confirm: () => void | Promise<unknown>
  }>

  export const NoData: DefineComponent<{
    description?: string
  }>

  export const StatusChip: DefineComponent<{
    tone?: 'neutral' | 'info' | 'success' | 'warning' | 'danger' | 'accent'
    label?: string
  }>
}

declare module 'vuedraggable' {
  import type { DefineComponent } from 'vue'
  const draggable: DefineComponent<Record<string, unknown>>
  export default draggable
}
