import { resolve } from 'node:path'
import { readFileSync, rmSync, writeFileSync } from 'node:fs'
import vue from '@vitejs/plugin-vue'
import { build } from 'vite'

const outDir = resolve(import.meta.dirname, '../src/auto_mas_maaend_adapter/ui')

for (const legacy of ['script.html', 'user.html', 'plan.html', 'assets']) {
  rmSync(resolve(outDir, legacy), { recursive: true, force: true })
}

const globals = {
  vue: '__AUTO_MAS_HOST__.vue',
  'vue-i18n': '__AUTO_MAS_HOST__.vueI18n',
  'ant-design-vue': '__AUTO_MAS_HOST__.antd',
  '@ant-design/icons-vue': '__AUTO_MAS_HOST__.icons',
  '@auto-mas/host': '__AUTO_MAS_HOST__.host',
  '@auto-mas/controls': '__AUTO_MAS_HOST__.controls',
  '@auto-mas/ui': '__AUTO_MAS_HOST__.ui',
  '@auto-mas/blocks': '__AUTO_MAS_HOST__.blocks',
  vuedraggable: '__AUTO_MAS_HOST__.vuedraggable',
  dayjs: '__AUTO_MAS_HOST__.dayjs',
}
const external = Object.keys(globals)

const entries = [
  { name: 'script', entry: resolve(import.meta.dirname, 'src/entries/script.ts') },
  { name: 'user', entry: resolve(import.meta.dirname, 'src/entries/user.ts') },
  { name: 'plan', entry: resolve(import.meta.dirname, 'src/entries/plan.ts') },
]

for (const { name, entry } of entries) {
  await build({
    configFile: false,
    root: import.meta.dirname,
    publicDir: false,
    plugins: [vue()],
    define: {
      'process.env.NODE_ENV': JSON.stringify('production'),
    },
    build: {
      outDir,
      emptyOutDir: false,
      assetsInlineLimit: 0,
      cssCodeSplit: false,
      lib: {
        entry,
        name: '__AUTO_MAS_PLUGIN_MODULE__',
        formats: ['iife'],
        fileName: () => `${name}.js`,
      },
      rolldownOptions: {
        external,
        output: {
          exports: 'default',
          globals,
          assetFileNames: assetInfo =>
            assetInfo.names?.some(file => file.endsWith('.css')) ? `${name}.css` : '[name][extname]',
        },
      },
    },
  })
  // 构建后的完整样式归属插件根节点，覆盖 Vue scoped 与公共面板样式。
  const stylesheet = resolve(outDir, `${name}.css`)
  const css = readFileSync(stylesheet, 'utf8')
  writeFileSync(
    stylesheet,
    `@scope (.mas-plugin-root[data-plugin-id="maaend_adapter"]) {\n${css}\n}\n`
  )
}
