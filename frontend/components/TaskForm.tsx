"use client";

import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { saveJob, type Job } from "../portfolio/runtime";

export default function TaskForm({job}: {job?: Job}) {
  const [open, setOpen] = useState(false)
  const [kind, setKind] = useState("oneshot")
  const [custom, setCustom] = useState(false)
  const when = useRef("")
  const cfg = job?.trigger_config
  function show() {
    const date = new Date(cfg?.run_at || 0)
    when.current = +date > Date.now() ? new Date(+date - date.getTimezoneOffset()*60000).toISOString().slice(0,19) : ""
    setCustom(!!when.current)
    setKind(job?.type || "oneshot")
    setOpen(true)
  }
  function submit(e:React.FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const data = new FormData(e.currentTarget)
    const val = (field:string) => String(data.get(field) || "").trim()
    try {
      const prompt = val("prompt")
      if (!prompt) throw Error("Enter a task.")
      const from = Number(val("from")), until = Number(val("until"))
      if (kind === "heartbeat" && from >= until) throw Error("End hour must follow start hour.")
      saveJob({
        id:job?.id, name:val("name") || prompt.slice(0,45), prompt, type:kind,
        action:val("action") as Job["action"],
        trigger_config: kind === "oneshot" ? {run_at:new Date(custom ? Date.parse(val("date")) : Date.now()+10000).toISOString()}
          : kind === "cron" ? {cron:val("cron"),tz:val("tz")}
          : {interval_minutes:Number(val("minutes")),start_hour:from,end_hour:until}
      })
      setOpen(false)
    } catch (error) { alert(String(error)) }
  }
  return <>
    <button className="btn-ghost" onClick={show}>{job ? "Edit task" : "+ New task"}</button>
    {open && createPortal(<div className="task-overlay">
      <form className="task-form" onSubmit={submit} role="dialog" aria-label="Schedule a task">
        <h2>{job ? "Edit task" : "New task"}</h2>
        <label>Name<input name="name" maxLength={60} defaultValue={job?.name} placeholder="Optional"/></label>
        <label>Action<select name="action" defaultValue={job?.action || "reminder"}>
          <option value="reminder">Reminder</option><option value="ai">Run AI prompt</option>
        </select></label>
        <label>Task or prompt<textarea required maxLength={320} name="prompt" defaultValue={job?.prompt}/></label>
        <label>Schedule<select value={kind} onChange={e => setKind(e.target.value)}>
          <option value="oneshot">Once</option><option value="interval">Interval</option>
          <option value="cron">Cron</option><option value="heartbeat">Heartbeat</option>
        </select></label>
        {kind === "oneshot" ? <>
          <label>When<select value={String(custom)} onChange={e => setCustom(e.target.value === "true")}>
            <option value="false">In 10 seconds</option><option value="true">Pick local time</option>
          </select></label>
          {custom && <input required aria-label="Local time" type="datetime-local" step="1" name="date" defaultValue={when.current}/>}
        </> : kind === "cron" ? <>
          <label>Cron expression<input required name="cron" maxLength={80} defaultValue={cfg?.cron || "0 9 * * *"}/></label>
          <label>Time zone<input required name="tz" maxLength={50} defaultValue={cfg?.tz || "UTC"}/></label>
        </> : <>
          <label>Every (minutes)<input type="number" min="1" max="43200" required name="minutes" defaultValue={cfg?.interval_minutes || 30}/></label>
          {kind === "heartbeat" && <div className="flex gap-2">
            <label>Start hour<input type="number" required min="0" max="23" name="from" defaultValue={cfg?.start_hour ?? 8}/></label>
            <label>End hour<input type="number" required min="1" max="24" name="until" defaultValue={cfg?.end_hour ?? 22}/></label>
          </div>}
        </>}
        <p>Runs in this tab. AI jobs use the local model without chat context. Saving enables the job.</p>
        <div className="flex justify-between"><button type="button" className="btn-ghost" onClick={()=>setOpen(false)}>Discard</button><button className="btn-ghost">Save task</button></div>
      </form>
    </div>,document.body)}
  </>
}
