import { Cron } from 'croner'
import type { Message } from '../components/MessageBubble'

export const browser = process.env.NEXT_PUBLIC_PORTFOLIO === '1'
const prefix = 'nexus.public.v1.'
export const threadKey = browser ? prefix + 'thread' : 'gpa_thread_id'
type FileEntry = { name: string; path: string; content: string }
type Snapshot = { checkpointId: string; createdAt: string; messages: Message[] }
type Run = { id: number; started_at: string; status: string; output?: string; error?: string }
export type Job = {
  id: string; name: string; prompt: string; type: string; enabled: number
  trigger_config: { cron?: string; tz?: string; interval_minutes?: number; run_at?: string; start_hour?: number; end_hour?: number }
  action: 'ai' | 'reminder'; next_run_time: string | null; runs: Run[]
  status: string; attempts: number
}
type Input = {role: string; content: string}
const iso = (ms = Date.now()) => new Date(ms).toISOString()
const seed = () => [{
  name: 'schedule.md', path: 'cron/schedule.md',
  content: '# Local example. Reload in Scheduler to import this daily prompt.\n- id: writing-break\n  cron: "0 15 * * *"\n  tz: UTC\n  prompt: "Write a short poem about a forest."'
}, {name:'notes.txt',path:'notes.txt',content:'Garden plan\nPlant basil in April. Water the tomatoes before breakfast.'}]

function read<T>(key: string, fallback: T): T {
  const data = localStorage.getItem(prefix + key)
  return data ? JSON.parse(data) : fallback
}
function write(key: string, value: unknown) {
  try { localStorage.setItem(prefix + key, JSON.stringify(value)); window.dispatchEvent(new Event("workspace-change")) }
  catch { throw Error('Browser storage full. Clear some workspace files or reset.') }
}
export function restore(id?: string) {
  const history = read<Snapshot[]>('history', [])
  return (id ? history.find(row => row.checkpointId === id) : history[0])?.messages || []
}
export function checkpoint(messages: Message[]) {
  if (!messages.length || messages.some(m => m.isStreaming)) return
  const history = read<Snapshot[]>('history', [])
  const recent = messages.slice(-40)
  if (JSON.stringify(history[0]?.messages) === JSON.stringify(recent)) return
  write('history', [{checkpointId:crypto.randomUUID(), createdAt:iso(), messages:recent}, ...history.slice(0,9)])
}
export function clearChat() {
  localStorage.removeItem(prefix + 'history')
  localStorage.removeItem(threadKey)
  window.dispatchEvent(new Event("workspace-change"))
}
export function reset() {
  if (!confirm('Clear chat, files, jobs and run history in this browser? Cached model files may remain.')) return
  worker?.terminate()
  clearChat()
  for (const key of ['jobs','files']) localStorage.removeItem(prefix + key)
  localStorage.removeItem('assistant.v1')
  location.reload()
}

let worker: Worker | undefined
let busy = false
let activeJob: Job | undefined
let cancel: (() => void) | undefined
let jobs: Job[] = []
let publish: (event: Record<string,unknown>) => void = () => {}
const status = (message: string) => publish({type:'model',message})
const notify = (message: string) => publish({type:'notification',message})
function persist() {
  write('jobs', jobs)
  publish({type:'scheduler_update'})
}

async function generate(inputs: Input[], token?: (value:string) => void) {
  if (busy) throw Error('A scheduled prompt is running. Wait for its result, then retry.')
  busy = true
  status('Loading SmolLM2…')
  try {
    return await new Promise<string>((resolve,reject) => {
      let timer: ReturnType<typeof setTimeout>
      function failed() {
        clearTimeout(timer)
        worker?.terminate()
        worker = undefined
        reject(Error('Model unavailable. Check network, device memory and WebAssembly support.'))
      }
      cancel = failed
      function watchdog() {
        clearTimeout(timer)
        timer = setTimeout(failed, 180000)
      }
      watchdog()
      worker ??= new Worker('/worker.js', {type:'module'})
      worker.onerror = failed
      worker.onmessage = ({data}) => {
        watchdog()
        if (data.failed) return failed()
        if (data.progress != null) status('Loading model · ' + data.progress + '%')
        if (data.ready) status('Generating on this device…')
        if (data.token) token?.(data.token)
        if (data.text) {
          clearTimeout(timer)
          resolve(data.text)
        }
      }
      worker.postMessage(inputs)
    })
  } finally {
    busy = false
    cancel = undefined
    status(worker ? 'SmolLM2 ready' : 'Model stopped')
  }
}

// Use the same typed SSE events as the original UI. Only generated tokens enter the reply.
export function chat(text: string, context: Message[], attachments: {content:string;is_text:boolean}[] = []) {
  const encoder = new TextEncoder()
  return new Response(new ReadableStream({
    async start(controller) {
      function emit(data: object) {
        controller.enqueue(encoder.encode('data: ' + JSON.stringify(data) + '\n\n'))
      }
      const thread = localStorage.getItem(threadKey) || crypto.randomUUID()
      emit({type:'thread_id', thread_id:thread})
      try {
        const prompt = [text, ...attachments.map(a => a.content)].join('\n')
        if (attachments.some(a => !a.is_text) || prompt.length > 1200)
          throw Error('Use plain text only, up to 1,200 characters including attachments.')
        const inputs = context.slice(-2).map(({role,content}) => ({role,content:content.slice(0,400)}))
        await generate([...inputs, {role:'user',content:prompt}], content => emit({type:'token',content}))
      } catch (error) { emit({type:'error',message:String(error)}) }
      emit({type:'done'})
      controller.close()
    }
  }))
}

export function nextTime(job: Job, now = Date.now()) {
  const cfg = job.trigger_config
  if (job.type === 'oneshot') return iso(Date.parse(cfg.run_at || ''))
  if (job.type === 'cron') {
    const date = new Cron(cfg.cron || '', {mode:'5-part',timezone:cfg.tz || 'UTC', paused:true}).nextRun(new Date(now))
    if (!date) throw Error('No future occurrence for this cron expression.')
    return date.toISOString()
  }
  const minutes = Number(cfg.interval_minutes)
  if (!Number.isInteger(minutes) || minutes < 1 || minutes > 43200) throw Error('Choose 1 to 43,200 minutes.')
  return iso(now + minutes * 60000)
}

export function saveJob(spec: Partial<Job>) {
  const old = jobs.find(j => j.id === spec.id)
  if (old && activeJob === old) throw Error('Disable the running job before editing.')
  if (!old && jobs.length >= 20) throw Error('Limit reached. Remove a job first.')
  const job = {...spec, id:spec.id || crypto.randomUUID(), enabled:1, attempts:0,
    runs:old?.runs || [], status:'Scheduled'} as Job
  job.next_run_time = nextTime(job)
  if (Date.parse(job.next_run_time) <= Date.now()) throw Error('Choose a future time.')
  jobs = [job, ...jobs.filter(j => j.id !== job.id)]
  persist()
}

function finishRun(job: Job, state: string, output?: string, error?: string) {
  const run = job.runs[0]
  Object.assign(run, {status:state, output, error, finished_at:iso()})
  if (state === 'error' && job.attempts === 1) {
    job.status = 'Retrying'
    job.next_run_time = iso(Date.now()+6000)
    notify(job.name + ' failed. Retrying in six seconds.')
  } else {
    job.status = state === 'ok' ? 'Completed' : state === 'error' ? 'Failed' : 'Skipped'
    job.attempts = 0
    if (job.type === 'oneshot' || state === 'error') job.enabled = 0
    job.next_run_time = job.enabled ? nextTime(job) : null
    if (state === 'error') notify(job.name + ' stopped. Use Run now to retry.')
  }
  persist()
}

export function complete(jobId:string) {
  const job = jobs.find(j => j.id === jobId)
  if (job?.status === 'Due') finishRun(job, 'ok', job.prompt)
}

function disable(job:Job) {
  if (activeJob === job) cancel?.()
  if (job.runs[0]?.status === 'running') Object.assign(job.runs[0], {status:'skipped',error:'Cancelled'})
  Object.assign(job,{enabled:0,status:'Cancelled',attempts:0,next_run_time:null})
}
export function removeJob(id:string) {
  const job = jobs.find(j => j.id === id)
  if (!job || !confirm('Remove this task and its run history?')) return
  disable(job)
  jobs = jobs.filter(j => j !== job)
  persist()
}

async function run(job: Job, manual = false) {
  if (['Running','Due'].includes(job.status) || (job.action === 'ai' && busy)) {
    if (manual) notify('Finish the current run first.')
    return
  }
  const cfg = job.trigger_config
  job.attempts++
  job.status = 'Running'
  job.next_run_time = null
  job.runs.unshift({id:Date.now(),started_at:iso(),status:'running'})
  job.runs = job.runs.slice(0,10)
  if (!manual && job.type === 'heartbeat') {
    const hour = new Date().getHours()
    if (hour < (cfg.start_hour ?? 8) || hour >= (cfg.end_hour ?? 22)) {
      finishRun(job,'skipped',undefined,'Outside active hours')
      return
    }
  }
  if (job.action === 'reminder') {
    job.status = 'Due'
    notify(job.name + ' · ' + job.prompt + ' · Mark complete in Scheduler.')
    persist()
    return
  }
  activeJob = job
  persist()
  try {
    const output = await generate([{role:'user',content:job.prompt}])
    if (job.status !== 'Running') return
    finishRun(job, 'ok', output)
    publish({type:'scheduler_result',source:job.name,content:output})
  } catch (error) {
    if (job.status === 'Running') finishRun(job,'error',undefined,String(error))
  } finally { activeJob = undefined }
}

function pulse() {
  for (const job of jobs) {
    if (job.enabled && job.next_run_time && Date.parse(job.next_run_time) <= Date.now()) void run(job)
  }
}

export function start(listener: (event:Record<string,unknown>) => void) {
  publish = listener
  jobs = read<Job[]>('jobs',[])
  for (const job of jobs) {
    if (job.status === 'Running') finishRun(job,'error',undefined,'Tab closed')
    if (job.status === 'Due') notify(job.name + ' is due. Open Scheduler to complete it.')
  }
  const timer = setInterval(pulse,1000)
  document.addEventListener('visibilitychange',pulse)
  return () => {
    clearInterval(timer)
    document.removeEventListener('visibilitychange',pulse)
    publish = () => {}
  }
}

function reloadSchedule() {
  const text = read('files',seed()).find(f => f.path === 'cron/schedule.md')?.content || ''
  let count = 0
  for (const block of text.split(/^- id:/m).slice(1,21)) {
    const id = block.trim().split(/\s/)[0]
    if (!/^[\w-]{1,60}$/.test(id) || jobs.some(j => j.id === id)) continue
    const cron = block.match(/cron:\s*"([^"]+)"/)?.[1]
    const prompt = block.match(/prompt:\s*"([^"]+)"/)?.[1]
    const tz = block.match(/tz:\s*(\S+)/)?.[1] || 'UTC'
    if (!cron || !prompt || prompt.length > 320) continue
    saveJob({id,name:id,type:'cron',action:'ai',prompt,trigger_config:{cron,tz}})
    count++
  }
  notify('Imported ' + count + ' new jobs from cron/schedule.md.')
}

export async function request(url: string, options: RequestInit = {}): Promise<Response> {
  if (!browser) return fetch(url, options)
  const {pathname,searchParams} = new URL(url,location.origin)
  const path = searchParams.get('path')
  if (pathname.startsWith('/api/threads/')) {
    const history = read<Snapshot[]>('history',[]).map(({messages,...row}) =>
      ({...row,messageCount:messages.length,next:[]}))
    return Response.json({history})
  }
  if (pathname.startsWith('/api/scheduler/')) {
    const job = jobs.find(j => j.id === pathname.split('/')[4])
    if (pathname.endsWith('/reload')) {
      try { reloadSchedule() } catch (error) { notify(String(error)) }
    } else if (job) {
      if (pathname.endsWith('/runs')) return Response.json({runs:job.runs})
      if (pathname.endsWith('/run')) void run(job,true)
      if (options.method === 'PATCH') {
        if (job.enabled) disable(job)
        else {
          job.enabled = 1
          job.status = 'Scheduled'
          job.next_run_time = nextTime(job)
        }
        persist()
      }
    }
    return Response.json({jobs})
  }
  if (!pathname.startsWith('/api/workspace')) throw Error('Requires the private local backend.')
  const files = read('files',seed())
  if (pathname.endsWith('/clear')) write('files',[])
  if (pathname.endsWith('/upload') && options.body instanceof FormData) {
    for (const f of options.body.getAll('files')) {
      if (!(f instanceof File) || !/\.(md|txt|csv|json|py|js|ts|css|html|xml|log)$/i.test(f.name)
        || f.size > 32000 || files.length >= 12) {
        notify('Use text files up to 32 KB each. Maximum 12 files.')
        continue
      }
      const name = f.name.replace(/[\\/]/g,'_')
      const path = name === 'schedule.md' ? 'cron/schedule.md' : name
      if (files.some(row => row.path === path)) {notify('Edit or remove the existing ' + name + ' first.'); continue}
      files.push({path,name,content:await f.text()})
    }
    write('files',files)
  }
  if (path) {
    const file = files.find(f => f.path === path)
    if (!file) throw Error('File unavailable')
    if (options.method === 'DELETE') write('files',files.filter(f => f !== file))
    if (options.method === 'PUT') {
      if (String(options.body).length > 32000) throw Error('File exceeds 32,000 characters.')
      file.content = String(options.body)
      write('files',files)
    }
    return new Response(file.content)
  }
  return Response.json({files:files.map(({path,name}:FileEntry)=>({path,name}))})
}
