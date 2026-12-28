import {cp, mkdtemp} from 'node:fs/promises'
import {resolve} from 'node:path'
import {execFileSync} from 'node:child_process'
import { mkdir, copyFile, writeFile, readdir, readFile } from 'node:fs/promises'
import { createHash } from 'node:crypto'
import { setTimeout as sleep } from 'node:timers/promises'

const revision = '12fd25f77366fa6b3b4b768ec3050bf629380bac'
const base = 'https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct/resolve/' + revision + '/'
const sha = 'ecc1a19eece6494e2963cf74f78ace35916e8d0b803168ddd41db00979f18e39'
const vendor = 'node_modules/@huggingface/transformers/'



async function fetchAsset(url, weights = false) {
  for (let attempt = 1; ; attempt++) {
    try {
      const response = await fetch(url, {signal: AbortSignal.timeout(120000)})
      if (!response.ok) throw Error('HTTP ' + response.status)
      const data = Buffer.from(await response.arrayBuffer())
      if (weights && createHash('sha256').update(data).digest('hex') !== sha)
        throw Error('Incorrect model digest')
      return data
    } catch (error) {
      if (attempt === 3) throw error
      await sleep(attempt * 2000)
    }
  }
}


// Build the same Next app in a fresh directory without API routes, .env files or server state.
const root = await mkdtemp('.nexus-build-')
for (const item of ['tsconfig.json','next.config.ts','tailwind.config.ts','postcss.config.mjs','components','portfolio']) {
  await cp(item, root + '/' + item, {recursive:true})
}
await mkdir(root + '/app')
for (const name of ['page.tsx','layout.tsx','loading.tsx','globals.css','error.tsx','global-error.tsx','not-found.tsx']) {
  await copyFile('app/' + name, root + '/app/' + name)
}
execFileSync(process.execPath, [resolve('node_modules/next/dist/bin/next'), 'build'], {
  cwd:root, stdio:'inherit', env:{ ...process.env, NEXT_PUBLIC_PORTFOLIO:'1',
    NEXT_TELEMETRY_DISABLED:'1', RAYON_NUM_THREADS:'1', UV_THREADPOOL_SIZE:'1' }
})
const output = root + '/out'
const assets = output + '/assets/v1/'
const model = assets + 'smol/'
await mkdir(model + 'onnx', {recursive:true})
await copyFile('portfolio/worker.js',output + '/worker.js')
for (const name of ['syne','outfit','jetbrains-mono'])
  await copyFile('node_modules/@fontsource-variable/' + name + '/LICENSE',output + '/' + name + '-license.txt')
for (const file of ['transformers.min.js', 'ort-wasm-simd-threaded.jsep.wasm', 'ort-wasm-simd-threaded.jsep.mjs']) {
  await copyFile(vendor + 'dist/' + file, assets + file)
}
await copyFile(vendor + 'LICENSE', output + '/apache.txt')
if (!process.argv.includes('--ui-only')) {
await writeFile(output + '/onnx.txt', await fetchAsset('https://raw.githubusercontent.com/microsoft/onnxruntime/89f8206ba4/LICENSE'))
for (const file of ['config.json', 'tokenizer.json', 'tokenizer_config.json', 'generation_config.json', 'onnx/model_quantized.onnx']) {
  const weight = file.endsWith('.onnx')
  const data = await fetchAsset(base + file, weight)
  if (weight) {
    const size = 4 * 1024 * 1024
    for (let offset = 0; offset < data.length; offset += size) {
      await writeFile(model + file + '.' + offset / size, data.subarray(offset, offset + size))
    }
  } else {
    JSON.parse(data)
    await writeFile(model + file, data)
  }
}
}
for (const file of await readdir(output, {recursive: true, withFileTypes: true})) {
  if (!file.isFile()) continue
  const path = file.parentPath + '/' + file.name
  const data = await readFile(path)
  if (!/\.(wasm|onnx\.\d+)$/.test(path) && /-----BEGIN .*PRIVATE KEY-----|gh[pousr]_[\w]{30,}|AIza[\w-]{35}|(?:GOOGLE|TAVILY|DAYTONA)_API_KEY|[\\/]workspace[\\/]core/i.test(data))
    throw Error('Unexpected private content in ' + path)
  if (/[/\\](api|workspace|backend|[.]env)([/\\]|$)/.test(path) || path.endsWith('.map')) throw Error('Unexpected output ' + path)
  console.log(path, data.length)
}

// A stable output path for clean remote builds. Local rebuilds keep earlier outputs separate.
if (process.env.VERCEL) await cp(output,'browser-dist',{recursive:true,errorOnExist:true,force:false})
console.log('Static output', output)
