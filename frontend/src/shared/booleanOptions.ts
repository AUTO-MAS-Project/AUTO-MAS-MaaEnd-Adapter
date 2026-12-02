/** 布尔选择项：对齐 v5.10.0-beta.1 的「是 / 否」下拉，而不是开关。 */
export function booleanOptions(t: (key: string) => string) {
  return [
    { label: t('yes'), value: true },
    { label: t('no'), value: false },
  ]
}
