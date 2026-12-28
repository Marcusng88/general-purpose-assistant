import { pipeline, env, TextStreamer } from './assets/v1/transformers.min.js'

env.allowLocalModels = true
env.allowRemoteModels = false
env.localModelPath = '/assets/v1/'
env.backends.onnx.wasm.wasmPaths = new URL('./assets/v1/', self.location.href).href
env.backends.onnx.wasm.numThreads = 1

// The browser's HTTP cache retains complete immutable parts across retries.
// Stream them into one pre-sized buffer in Transformers.js, one request at a time.
const bytes = 137147981
const chunk = 4 * 1024 * 1024
env.useCustomCache = true
env.customCache = {
  async put() {}, // Other files use the browser HTTP cache directly.
  async match(path) {
    if (path !== '/assets/v1/smol/onnx/model_quantized.onnx') return
    let offset = 0
    const stream = new ReadableStream({
      async pull(controller) {
        const res = await fetch(path + '.' + offset / chunk, {signal: AbortSignal.timeout(60000)})
        if (!res.ok) throw Error('Model download failed: ' + res.status)
        const part = new Uint8Array(await res.arrayBuffer())
        if (part.length !== Math.min(chunk, bytes - offset)) throw Error('Incomplete model part')
        controller.enqueue(part)
        offset += part.length
        if (offset === bytes) controller.close()
      }
    })
    return new Response(stream, {headers: {'Content-Length':String(bytes)}})
  }
}

let generator
self.onmessage = async ({data: messages}) => {
  try {
    generator ??= await pipeline('text-generation', 'smol', {
      device: 'wasm', dtype: 'q8',
      progress_callback(event) {
        if (event.status === 'progress' && event.file.endsWith('.onnx'))
          postMessage({progress: Math.round(event.loaded / bytes * 100)})
      }
    })
    postMessage({ready: true})
    const streamer = new TextStreamer(generator.tokenizer, {
      skip_prompt: true, skip_special_tokens: true,
      callback_function: token => postMessage({token})
    })
    const [answer] = await generator(messages, {
      max_new_tokens: 80, do_sample: false, repetition_penalty: 1.12,
      return_full_text: false, streamer
    })
    const text = answer.generated_text.at(-1).content.trim()
    if (!text) throw Error('Empty generation')
    postMessage({text})
  } catch (error) {
    console.error(error)
    postMessage({failed: true})
  }
}
