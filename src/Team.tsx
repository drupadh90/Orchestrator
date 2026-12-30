import type { ComponentChildren } from 'preact'
import { useEffect, useRef, useState } from 'preact/hooks'
import { Building2, ChevronLeft, Maximize, Minimize, Plus, Play, X, Pause, UserPlus } from 'lucide-preact'
import { type Run, type Agent, type Workspace, active, call, elapsed } from './client'
import { Modal, Emblem, RunStatus } from './ui'
import type { Office, Seat, View } from './office'

const names = ['Main office','Research','Software engineering','Subagents','Clippers','YouTube','More teams']
const colors = ['#70dfbf','#78c1ed','#9caefe','#d0a4ff','#f5a886','#f08699','#f7c970']
const color = (i:number) => colors[i % colors.length]
const floorOf = (i:number) => Math.ceil(i / 2)
function group(a:Agent) {
  if (a.remoteAction || /bot|dots|duet|muse/.test(a.provider || a.id)) return 'Bots'
  if (a.type === 'api') return 'Models'
  if (a.kind==='acp'|| a.kind==='mcp'||a.id==='t3') return 'Harnesses'
  return 'Coding agents'
}
function defaultTeam(a:Agent) {
  if (group(a)==='Coding agents') return 2
  return group(a)==='Bots' ? 1 : 3
}
type Org = {teams:string[], assignments:Record<string,number>}
function organization(key:string):Org {
  try { const value=JSON.parse(localStorage.getItem(key)||'null')
    if (value && Array.isArray(value.teams) && value.assignments) return value
  } catch { /* fresh organization */ }
  return {teams:names,assignments:{}}
}
function useNow(live:boolean){
  const [now,set]=useState(Date.now()/1000)
  useEffect(()=>{
    if (!live) return
    const timer=setInterval(()=>set(Date.now()/1000),1000)
    return ()=>clearInterval(timer)
  },[live])
  return now
}
export function Taskbar({workspace:w,approval,jump}:{workspace?:Workspace,approval:boolean,jump:(r:Run)=>void}){
  const runs=w?.runs.filter(active)||[]
  const now=useNow(!!runs.length)
  const org=organization('teams:'+w?.settings.dataDir)
  return <div class="tasks">
    <h2>Current tasks</h2>
    <div class="task-strip">{!runs.length && <span class="muted">No active tasks</span>}
      {runs.map(r=>{
        const a=w?.agents.find(a=>a.id===r.agent)
        return <button key={r.id} onClick={()=>jump(r)} title={r.task}>
          <i style={{background:color(org.assignments[r.agent]??(a?defaultTeam(a):0))}}/>
          <span class="truncate">{r.test?'Connection test':r.task}</span><b>@{r.agent}</b>
          <code>{r.started?elapsed(now-r.started):'Queued'}</code>
        </button>
      })}
    </div>
    <span>Runs today <strong>{w?.today??'—'}</strong></span>
    <span class={approval?'warning alert':''}>Approvals <strong>{Number(approval)}</strong></span>
    <span title="Cost and usage were not supplied by these workers">Spend / tokens —</span>
  </div>
}

type Props = {workspace:Workspace,night:boolean,activePage:boolean,show:(run:Run)=>void,connect:()=>void,children:ComponentChildren,jump?:Run}
export function Team(props:Props){
  return <WorkspaceTeam key={props.workspace.settings.dataDir} {...props}/>
}
function WorkspaceTeam({workspace:w,night,activePage,show,connect,jump,children}:Props){
  const key='teams:'+w.settings.dataDir
  const [org,setOrg]=useState(()=>organization(key))
  const [editing,setEditing]=useState(false)
  const [name,setName]=useState('')
  const [detail,details]=useState<Agent>()
  const [floor,setFloor]=useState(-1)
  const [room,setRoom]=useState(false)
  const [tour,setTour]=useState(false)
  const [focus,setFocus]=useState('')
  const [fallback,setFallback]=useState(false)
  const [full,setFull]=useState(false)
  const [logs,setLogs]=useState<Record<string,string>>({})
  const [labels,setLabels]=useState<{id:string,x:number,y:number}[]>([])
  const host=useRef<HTMLDivElement>(null)
  const office=useRef<Office|null>(null)
  const quality=localStorage.getItem('quality')||'Auto'
  const agents=w.agents.filter(a=>a.connected || w.runs.some(r=>r.agent===a.id && active(r)))
  const running=w.runs.filter(active)
  const team=(a:Agent)=>org.assignments[a.id]??defaultTeam(a)
  const count=Math.ceil((org.teams.length-1)/2)+1
  const indices=(f:number)=>f===0?[0]:[f*2-1,f*2].filter(i=>i<org.teams.length)
  const title=(f:number)=>indices(f).map(i=>org.teams[i]).join(' · ')
  const last=(id:string)=>running.find(r=>r.agent===id)||w.runs.find(r=>r.agent===id)
  const members=(f:number)=>agents.filter(a=>f===0 || floorOf(team(a))===f)
  function save(next:Org){localStorage.setItem(key,JSON.stringify(next));setOrg(next)}
  function select(f:number, who=''){
    setFloor(f);setFocus(who);setRoom(!!who);setTour(false)
  }
  function inspect(a:Agent) {
    select(floor===0?0:floorOf(team(a)),a.id)
    details(a)
  }
  useEffect(()=>{
    if (jump) {
      const a=agents.find(a=>a.id===jump.agent)
      if (a) select(floorOf(team(a)),a.id)
      else show(jump)
    }
  },[jump])
  useEffect(()=>{
    if (!activePage) { setTour(false); setFull(false); setFloor(-1); return }
    function esc(e:KeyboardEvent){
      if (e.key==='Escape' && !e.defaultPrevented && !document.querySelector('dialog[open]') && !(e.target instanceof HTMLTextAreaElement)){
        select(-1);setFull(false)
      }
    }
    window.addEventListener('keydown',esc)
    return ()=>window.removeEventListener('keydown',esc)
  },[activePage])
  useEffect(()=>{
    if (!tour) return
    const timer=window.setInterval(()=>{
      if (document.hidden || document.querySelector('dialog[open]')) return
      setFloor(f=>(f+1)%count)
    },6500)
    return ()=>clearInterval(timer)
  },[tour,count])
  const liveIds=running.filter(r=>r.started).map(r=>r.id).join(',')
  useEffect(()=>{
    if(!activePage || floor<0 || !liveIds) return
    let off=false, timer=0
    async function check(){
      const items=await Promise.all(liveIds.split(',').map(async id=>{
        try {
          const {text}=await call<{text:string}>('run.log',{id,window:true})
          return [id,text.trim().split('\n').pop()?.slice(0,110)||'']
        } catch {return [id,'']}
      }))
      if(!off){setLogs(Object.fromEntries(items));timer=window.setTimeout(check,2800)}
    }
    void check()
    return ()=>{off=true;clearTimeout(timer)}
  },[activePage,liveIds,floor])
  const seats:Seat[]=agents.map(a=>{
    const run=running.find(r=>r.agent===a.id)
    return {id:a.id,team:team(a),working:run?.status==='running',run:run?.id||'',color:color(team(a))}
  })
  const callbacks=useRef({select,inspect,agents})
  callbacks.current={select,inspect,agents}
  const view=useRef<View>(null!)
  view.current={floor,room,night,focus,tour,seats,count,quality}
  useEffect(()=>{
    if (!activePage || quality==='2D') { setFallback(true);return }
    let cancelled=false
    void import('./office').then(({createOffice})=>{
      if (cancelled || !host.current) return
      office.current=createOffice(host.current,view.current,setLabels,(f,id)=>{
        if (id) {
          const a=callbacks.current.agents.find(a=>a.id===id)
          if(a) callbacks.current.inspect(a)
        } else callbacks.current.select(f)
      })
      setFallback(false)
    }).catch(()=>setFallback(true))
    return ()=>{ cancelled=true;office.current?.dispose();office.current=null }
  },[activePage,quality])
  useEffect(()=>office.current?.update(view.current),[JSON.stringify(view.current)])
  const expanded=full || floor>=0
  const target=detail && last(detail.id)
  const report=w.reports.find(r=>r.agent===detail?.id&&!r.test)
  const events=w.runs.filter(r=>members(floor).some(a=>a.id===r.agent))
  function roster(a:Agent) {
    const run=running.find(r=>r.agent===a.id)
    return <button class={'person '+(focus===a.id?'selected':'')} key={a.id} onClick={()=>inspect(a)}>
      <Emblem id={a.id}/><span><strong>{a.name}</strong><small>{org.teams[team(a)]}</small></span>
      <small class={run?'positive':'muted'}>{run?.status==='running'?'Working':run?'Queued':a.connected?'Idle':'Offline'}</small>
    </button>
  }
  return <div class="desk">
    <div class="roster">
      <h2>Connected agents</h2>
      {!agents.length&&<p>Connect a worker to add a seat to the office.</p>}
      {['Coding agents','Bots','Harnesses','Models'].map(g=>{
        const list=agents.filter(a=>group(a)===g)
        return list.length>0&&<section key={g}><p>{g}</p>{list.map(roster)}</section>
      })}
      <button class="button small" onClick={connect}><UserPlus size={14}/>Connect</button>
    </div>
    <div class="center">{children}</div>
    <section class={'building '+(expanded?'expanded ':'')+(night?'night':'day')}>
      <header>
        {expanded?<button class="button small" onClick={()=>{select(-1);setFull(false)}}><ChevronLeft size={14}/>Chat</button>:<h2>Team building</h2>}
        {expanded&&<div class="floor-tabs">{Array.from({length:count+1},(_,n)=>n-1).map(f=>
          <button key={f} aria-pressed={floor===f} onClick={()=>{select(f);setFull(true)}}>{f<0?'Building':title(f)}</button>)}</div>}
        {floor>=0&&<div class="segmented">
          <button aria-pressed={!room} onClick={()=>select(floor)}>Plan</button>
          <button aria-pressed={room} onClick={()=>{setRoom(true);setTour(false)}}>Interior</button>
        </div>}
        <button class="icon ml-auto" title={expanded?'Exit building':'Expand building'} aria-label={expanded?'Exit building':'Expand building'} onClick={()=>{select(-1);setFull(!expanded)}}>{expanded?<Minimize size={15}/>:<Maximize size={15}/>}</button>
      </header>
      <div class="building-body">
        <div class={'viewport'+(floor<0&&!fallback?' exterior':'')}>
          <div ref={host} class="scene" aria-label="3D cutaway office"/>
          {floor<0 && <div class={'floors '+(fallback?'fallback':'')}>
            {Array.from({length:count},(_,f)=><div key={f} class="floor-row">
              {indices(f).map(i=>{
                const people=agents.filter(a=>i===0||team(a)===i)
                const busy=running.filter(r=>people.some(a=>a.id===r.agent))
                const reports=w.reports.filter(r=>!r.test&&r.disposition==='open'&&people.some(a=>a.id===r.agent))
                return <button key={i} style={{borderColor:color(i)}} class={busy.length?'lit':''} title={org.teams[i]+' · '+people.length+' members · '+busy.length+' active · '+reports.length+' reports'} onClick={()=>select(f)}>
                  <span>{org.teams[i]}</span>{!!busy.length&&<small> · {busy.length} active</small>}{!!reports.length&&<small> · {reports.length} new</small>}
                </button>
              })}
            </div>)}
          </div>}
          {floor>=0 && <>
            <div class="zones">{indices(floor).map(i=><strong key={i} style={{borderBottomColor:color(i)}}>{org.teams[i]}</strong>)}</div>
            {!room && <div class="zones bottom"><span>Pool</span><span>Lounge</span><span>Coffee bar</span></div>}
            {!fallback&&labels.map(l=>{
              const a=agents.find(a=>a.id===l.id)
              const r=running.find(r=>r.agent===a?.id)
              return <button class="nameplate" title={a?[a.name,org.teams[team(a)],r?(logs[r.id]||r.task):'Idle'].join(' · '):l.id==='@you'?'You':'Orchestrator'} key={l.id} style={{left:l.x+'%',top:l.y+'%'}} onClick={()=>{
                if(a) inspect(a)
                else {select(-1);setFull(false);requestAnimationFrame(()=>document.querySelector<HTMLTextAreaElement>('.composer textarea')?.focus())}
              }}>{a?a.name+' · '+(r?r.status:'Idle'):l.id==='@you'?'You':'Orchestrator'}
              {r&&<small>{logs[r.id]||r.task.slice(0,60)}</small>}
              {!a&&l.id!=='@you'&&running[0]&&<small>→ @{running[0].agent} · {running[0].goal?.choice?.effort||'default'}</small>}</button>
            })}
            {fallback&&<div class="flat"><p>2D floor view</p>{members(floor).map(roster)}</div>}
          </>}
        </div>
        {floor>=0&&<div class="timeline">
          <h2>Team · {members(floor).length}</h2>{members(floor).map(roster)}
          <h2>Task timeline</h2>
          {!events.length&&<p>No runs for this team yet.</p>}
          {events.map(r=><button key={r.id} onClick={()=>show(r)}><small>{r.started?new Date(r.started*1000).toLocaleTimeString():'Queued'} · @{r.agent}</small>
            <span>{r.task.slice(0,110)}</span><RunStatus status={r.status}/>
            {r.goal&&<small>Iteration {r.goal.iteration} · {r.goal.phase}</small>}
            {logs[r.id]&&active(r)&&<p>{logs[r.id]}</p>}</button>)}
        </div>}
      </div>
      <div class="building-tools">
        <button onClick={()=>{setTour(!tour);setFull(true);setRoom(true);setFocus('');if(floor<0)setFloor(0)}}>{tour?<Pause size={13}/>:<Play size={13}/>}{tour?'Pause tour':'Walkthrough'}</button>
        <button onClick={()=>setEditing(true)}><Plus size={14}/>Add team</button>
      </div>
    </section>
    {editing&&<Modal title="Add team" close={()=>setEditing(false)}>
      <form class="dialog-form" onSubmit={e=>{
        e.preventDefault()
        save({...org,teams:[...org.teams,name.trim()]})
        setName('');setEditing(false)
      }}>
        <label>Team name<input class="w-full mt-2" value={name} maxLength={28} required onInput={e=>setName(e.currentTarget.value)}/></label>
        <p class="my-3">Choose a connected agent to assign its team. Groups are saved on this desktop and don’t change routing.</p>
        <button class="button primary" disabled={!name.trim()||org.teams.includes(name.trim())||org.teams.length>=13} title="Enter a unique name · up to 13 teams">Add team</button>
      </form>
    </Modal>}
    {detail&&<Modal drawer title={detail.name} close={()=>details(undefined)}>
      <div class="drawer-content">
        <label>Team <select value={team(detail)} onChange={e=>save({...org,assignments:{...org.assignments,[detail.id]:Number(e.currentTarget.value)}})}>
          {org.teams.map((n,i)=>i>0&&<option key={n} value={i}>{n}</option>)}</select></label>
        <p>{group(detail)} · {detail.verification || 'Untested'}</p>
        {target?<><RunStatus status={target.status}/><strong>{target.task}</strong>
          <p>{target.started?elapsed((target.finished||Date.now()/1000)-target.started):'Queued'} · Spend / tokens unavailable</p>
          {target.goal&&<section>
            <h2>Iteration {target.goal.iteration} · {target.goal.phase}</h2>
            {target.goal.reason&&<p>{target.goal.reason}</p>}
            <h2>Acceptance checks</h2>
            <ul>{target.goal.criteria.map(c=><li key={c}>{c}</li>)}</ul>
            {target.goal.history?.at(-1)?.checks.map((c,i)=><p key={i}>{c}</p>)}
          </section>}
          {active(target)&&logs[target.id]&&<p>{logs[target.id]}</p>}
          <button class="button primary" onClick={()=>{details(undefined);show(target)}}>{active(target)?'View log and controls':'Open log'}</button></>:<p>No recent runs.</p>}
        {report&&<><h2>Last report</h2><div class="chat-text overflow-auto">{report.summary}</div></>}
      </div>
    </Modal>}
  </div>
}
