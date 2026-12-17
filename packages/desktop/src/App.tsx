import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ago, api, branchColor, conf, download, roleColor, short, type Approval, type Commit, type Op, type TimelineView } from './api'
import Lanes, { OP_STYLE, opText } from './Lanes'
import ImportPanel, { readDrop, readFile, type Imported, type Picked } from './Import'
import MergeView from './Merge'
import Review from './Review'
import Settings from './Settings'

type View = { name: 'history' } | { name: 'diff'; a: string; b: string } | { name: 'review'; rev: string } | { name: 'merge' } | { name: 'settings' }
type Refs = { branches: Record<string, string>; approvals: Approval[] }
type Since = { approval: (Approval & { commit: string }) | null; head?: string; ops?: Op[]; summary?: string }

export const btn = 'px-3 py-1.5 rounded-md text-sm border border-zinc-700 hover:bg-zinc-800 disabled:opacity-40 disabled:hover:bg-transparent'
export const btnPrimary = 'px-3 py-1.5 rounded-md text-sm bg-zinc-100 text-zinc-900 font-medium hover:bg-white disabled:opacity-40'

export default function App() {
  const [repos, setRepos] = useState<string[] | null>(null)
  const [repo, setRepo] = useState<string>('')
  const [refs, setRefs] = useState<Refs>({ branches: {}, approvals: [] })
  const [commits, setCommits] = useState<Commit[]>([])
  const [branch, setBranch] = useState('main')
  const [view, setView] = useState<View>({ name: 'history' })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [picked, setPicked] = useState<Picked | null>(null)
  const [dragging, setDragging] = useState(false)
  const fileInput = useRef<HTMLInputElement>(null)

  const loadRepos = useCallback(async function attempt(tries = 0): Promise<void> {
    try {
      const rs = (await api<{ name: string }[]>('/repos')).map(r => r.name)
      setRepos(rs)
      setRepo(cur => (cur && rs.includes(cur) ? cur : rs[0] ?? ''))
      setError('')
    } catch (e) {
      setRepos(null)
      // The desktop app starts its bundled server alongside the window; give it time to come up.
      if (tries < 20) { setError('Starting the Cutline server...'); setTimeout(() => attempt(tries + 1), 1000); return }
      setError(`Cannot reach the Cutline server at ${conf.server}. Start it with: cutline serve`)
    }
  }, [])

  const reload = useCallback(async () => {
    if (!repo) return
    try {
      const [r, c] = await Promise.all([
        api<Refs>(`/repos/${repo}/refs`),
        api<{ commits: Commit[] }>(`/repos/${repo}/commits?limit=500`),
      ])
      setRefs(r)
      setCommits(c.commits)
    } catch (e) { setError(String((e as Error).message)) }
  }, [repo])

  useEffect(() => { loadRepos() }, [loadRepos])
  useEffect(() => { reload() }, [reload])

  async function seed() {
    setBusy(true)
    try {
      await api('/demo/seed', { body: {} })
      await loadRepos()
      setRepo('phone-review')
      await reload()
      setView({ name: 'history' })
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }

  async function pick(p: Promise<Picked>) {
    try { setPicked(await p); setError('') } catch (e) { setError((e as Error).message) }
  }

  async function imported(name: string, r: Imported) {
    setPicked(null)
    await loadRepos()
    if (name === repo) await reload() // same project: no repo change to trigger the reload
    setRepo(name)
    setBranch(r.branch)
    setView({ name: 'history' })
    setNotice(r.status === 'unchanged' ? `No changes: ${r.branch} already has this version.` : `Saved on ${r.branch}. ${r.summary ?? ''}`)
  }

  const branches = Object.keys(refs.branches).sort((a, b) => (a === 'main' ? -1 : b === 'main' ? 1 : a.localeCompare(b)))

  return (
    <div className="h-full flex" onDragOver={e => { e.preventDefault(); setDragging(true) }} onDragLeave={e => { if (!e.relatedTarget) setDragging(false) }}
      onDrop={e => { e.preventDefault(); setDragging(false); pick(readDrop(e.dataTransfer)) }}>
      {dragging && <div className="fixed inset-0 z-40 pointer-events-none border-2 border-dashed border-sky-400/70 bg-sky-400/5 flex items-center justify-center text-lg text-sky-200">Drop an FCPXML export to save it as a version</div>}
      {picked && <ImportPanel picked={picked} repo={repo} repos={repos ?? []} branches={branches} branch={branch} onDone={imported} onCancel={() => setPicked(null)} />}
      <aside className="w-60 shrink-0 border-r border-zinc-800 bg-[#0f1013] flex flex-col">
        <div className="px-4 pt-4 pb-3 flex items-center gap-2">
          <svg width="22" height="22" viewBox="0 0 24 24" aria-hidden><rect x="2" y="5" width="9" height="5" rx="1" fill="#60a5fa" /><rect x="13" y="5" width="9" height="5" rx="1" fill="#3f3f46" /><rect x="2" y="14" width="5" height="5" rx="1" fill="#3f3f46" /><rect x="9" y="14" width="13" height="5" rx="1" fill="#fbbf24" /><path d="M12 2v20" stroke="#ef4444" strokeWidth="1.5" /></svg>
          <span className="font-semibold tracking-tight">Cutline</span>
        </div>
        {repos && repos.length > 0 && (
          <select value={repo} onChange={e => { setRepo(e.target.value); setBranch('main'); setView({ name: 'history' }) }}
            className="mx-3 mb-3 bg-zinc-900 border border-zinc-800 rounded-md px-2 py-1.5 text-sm" aria-label="Repository">
            {repos.map(r => <option key={r}>{r}</option>)}
          </select>
        )}
        <nav className="px-2 flex flex-col gap-0.5 text-sm">
          {([['history', 'History'], ['merge', 'Merge'], ['settings', 'Settings']] as const).map(([k, label]) => (
            <button key={k} onClick={() => setView({ name: k } as View)}
              className={`text-left px-2 py-1.5 rounded-md ${view.name === k ? 'bg-zinc-800 text-white' : 'text-zinc-400 hover:bg-zinc-900'}`}>{label}</button>
          ))}
        </nav>
        <div className="px-3 mt-3">
          <button className={`${btn} w-full`} onClick={() => fileInput.current?.click()}>Import from Final Cut</button>
          <input ref={fileInput} type="file" accept=".fcpxml,.xml,.edl,.otio" hidden onChange={e => { const f = e.target.files?.[0]; e.target.value = ''; if (f) pick(readFile(f)) }} />
        </div>
        {repo && (
          <div className="mt-5 px-2 min-h-0 overflow-auto">
            <div className="px-2 pb-1 text-[11px] uppercase tracking-wider text-zinc-500">Branches</div>
            {branches.map(b => (
              <button key={b} onClick={() => { setBranch(b); setView({ name: 'history' }) }}
                className={`w-full flex items-center gap-2 px-2 py-1.5 rounded-md text-sm ${branch === b ? 'bg-zinc-800' : 'hover:bg-zinc-900'}`}>
                <span className="w-2 h-2 rounded-full shrink-0" style={{ background: branchColor(b) }} />
                <span className="truncate">{b}</span>
                <span className="ml-auto mono text-[10px] text-zinc-500">{short(refs.branches[b])}</span>
              </button>
            ))}
          </div>
        )}
        <div className="mt-auto p-3 text-xs text-zinc-500 border-t border-zinc-800">Signed in as <span className="text-zinc-300">{conf.user}</span></div>
      </aside>

      <main className="flex-1 min-w-0 flex flex-col">
        {error && <div className="m-4 mb-0 px-3 py-2 rounded-md bg-red-950/60 border border-red-900 text-sm text-red-200 flex items-center gap-3">
          {error}<button className="ml-auto underline" onClick={() => { setError(''); loadRepos() }}>Retry</button></div>}
        {notice && <div className="m-4 mb-0 px-3 py-2 rounded-md bg-emerald-950/50 border border-emerald-900 text-sm text-emerald-200 flex items-center gap-3">
          {notice}<button className="ml-auto text-emerald-400 hover:text-emerald-200" onClick={() => setNotice('')} aria-label="Dismiss">Close</button></div>}
        {view.name === 'settings' ? <Settings onSaved={loadRepos} onSeed={seed} busy={busy} />
          : repos && repos.length === 0 ? <Empty onSeed={seed} busy={busy} />
          : !repo ? null
          : view.name === 'history' ? <History repo={repo} branch={branch} commits={commits} refs={refs} reload={reload} go={setView} />
          : view.name === 'diff' ? <DiffPage repo={repo} a={view.a} b={view.b} branches={branches} commits={commits} go={setView} />
          : view.name === 'review' ? <Review repo={repo} rev={view.rev} reload={reload} />
          : <MergeView repo={repo} branches={branches} onMerged={async () => { await reload(); setView({ name: 'history' }) }} />}
      </main>
    </div>
  )
}

function Empty({ onSeed, busy }: { onSeed: () => void; busy: boolean }) {
  return (
    <div className="m-auto text-center max-w-md">
      <h1 className="text-xl font-semibold mb-2">No repositories yet</h1>
      <p className="text-zinc-400 text-sm mb-5">In Final Cut, use File &gt; Export XML, then drop the file here or use Import from Final Cut. Or load the demo: a 12 minute phone review with editor, sound, color and graphics branches.</p>
      <button className={btnPrimary} onClick={onSeed} disabled={busy}>{busy ? 'Loading demo...' : 'Load demo repository'}</button>
    </div>
  )
}

function ApprovalBanner({ repo, branch, go }: { repo: string; branch: string; go: (v: View) => void }) {
  const [since, setSince] = useState<Since | null>(null)
  useEffect(() => {
    api<Since>(`/repos/${repo}/branches/${branch}/approval`).then(setSince).catch(() => setSince(null))
  }, [repo, branch])
  if (!since?.approval) return null
  const n = since.ops?.length ?? 0
  const a = since.approval
  return (
    <button onClick={() => n && go({ name: 'diff', a: a.commit, b: since.head! })}
      className={`w-full text-left mb-4 px-4 py-3 rounded-lg border flex items-center gap-3 ${n ? 'bg-amber-950/40 border-amber-800/70 hover:bg-amber-950/60' : 'bg-emerald-950/40 border-emerald-800/70'}`}>
      <span className={`w-2 h-2 rounded-full ${n ? 'bg-amber-400' : 'bg-emerald-400'}`} />
      <span className="text-sm">
        Approved by <b>{a.reviewer}</b> on commit <span className="mono">{short(a.commit)}</span> {ago(a.at)}.{' '}
        {n ? <b>{n} change{n > 1 ? 's' : ''} since.</b> : 'No changes since.'}
        {n > 0 && <span className="text-zinc-400"> {since.summary}</span>}
      </span>
      {n > 0 && <span className="ml-auto text-xs text-amber-300 shrink-0">Open diff</span>}
    </button>
  )
}

function History({ repo, branch, commits, refs, reload, go }: {
  repo: string; branch: string; commits: Commit[]; refs: Refs; reload: () => Promise<void>; go: (v: View) => void
}) {
  const [sel, setSel] = useState<string | null>(null)
  const [detail, setDetail] = useState<Commit | null>(null)
  const [note, setNote] = useState('')
  const [newBranch, setNewBranch] = useState('')
  const [msg, setMsg] = useState('')

  // lanes: one column per branch, main first; commits sorted newest first
  const lanes = useMemo(() => {
    const names = [...new Set(['main', ...Object.keys(refs.branches).sort(), ...commits.map(c => c.branch)])]
    return new Map(names.map((n, i) => [n, i]))
  }, [commits, refs])
  const row = new Map(commits.map((c, i) => [c.id, i]))
  const heads = new Map<string, string[]>()
  for (const [b, h] of Object.entries(refs.branches)) heads.set(h, [...(heads.get(h) ?? []), b])
  const approved = new Set(refs.approvals.filter(a => a.status === 'approved').map(a => a.commit))
  const RH = 40, LW = 18, gw = lanes.size * LW + 16
  const x = (c: Commit) => 12 + (lanes.get(c.branch) ?? 0) * LW
  const y = (i: number) => i * RH + RH / 2

  useEffect(() => {
    const id = sel ?? refs.branches[branch]
    if (!id) return
    setSel(id)
    api<Commit>(`/repos/${repo}/commits/${id}`).then(setDetail).catch(() => setDetail(null))
  }, [sel, repo, branch, refs.branches])

  useEffect(() => { setSel(null) }, [branch])

  async function approve() {
    if (!detail) return
    await api(`/repos/${repo}/approvals`, { body: { commit: detail.id, note } })
    setNote('')
    setMsg(`Approved ${short(detail.id)}`)
    await reload()
  }

  async function save(format: string) {
    if (!detail) return
    try {
      const r = await download(`/repos/${repo}/commits/${detail.id}/export?format=${format}`)
      setMsg(`Saved ${r.name} to your Downloads.${r.notes ? ` ${r.notes}.` : ''}`)
    } catch (e) { setMsg((e as Error).message) }
  }

  async function makeBranch() {
    if (!detail || !newBranch.trim()) return
    try {
      await api(`/repos/${repo}/branches`, { body: { name: newBranch.trim(), from: detail.id } })
      setMsg(`Created ${newBranch.trim()}`)
      setNewBranch('')
      await reload()
    } catch (e) { setMsg((e as Error).message) }
  }

  return (
    <div className="flex-1 min-h-0 flex">
      <div className="flex-1 min-w-0 overflow-auto p-5">
        <ApprovalBanner repo={repo} branch={branch} go={go} />
        <div className="relative">
          <svg width={gw} height={commits.length * RH} className="absolute left-0 top-0">
            {commits.flatMap((c, i) => c.parents.filter(p => row.has(p)).map(p => {
              const pc = commits[row.get(p)!]
              const [x1, y1, x2, y2] = [x(c), y(i), x(pc), y(row.get(p)!)]
              return <path key={c.id + p} d={`M${x1},${y1} C${x1},${y1 + RH * 0.8} ${x2},${y2 - RH * 0.8} ${x2},${y2}`}
                stroke={branchColor(x1 === x2 ? c.branch : (c.parents[0] === p ? c.branch : pc.branch))} strokeOpacity={0.55} strokeWidth={2} fill="none" />
            }))}
            {commits.map((c, i) => (
              <circle key={c.id} cx={x(c)} cy={y(i)} r={c.parents.length > 1 ? 6 : 5} fill={c.id === sel ? '#fff' : '#0c0d10'}
                stroke={branchColor(c.branch)} strokeWidth={2.5} />
            ))}
          </svg>
          {commits.map(c => (
            <button key={c.id} onClick={() => setSel(c.id)} style={{ height: RH, paddingLeft: gw + 4 }}
              className={`w-full flex items-center gap-3 text-left rounded-md pr-3 ${c.id === sel ? 'bg-zinc-800/80' : 'hover:bg-zinc-900'}`}>
              <span className="truncate text-sm">{c.message}</span>
              {(heads.get(c.id) ?? []).map(b => (
                <span key={b} className="shrink-0 text-[11px] px-1.5 py-0.5 rounded border" style={{ borderColor: branchColor(b), color: branchColor(b) }}>{b}</span>
              ))}
              {approved.has(c.id) && <span className="shrink-0 text-[11px] px-1.5 py-0.5 rounded bg-emerald-900/60 text-emerald-300">approved</span>}
              <span className="ml-auto shrink-0 text-xs text-zinc-500">{c.author}</span>
              <span className="shrink-0 w-20 text-right text-xs text-zinc-500">{ago(c.created_at)}</span>
              <span className="shrink-0 mono text-xs text-zinc-600">{short(c.id)}</span>
            </button>
          ))}
          {commits.length === 0 && <p className="text-sm text-zinc-500">No commits yet.</p>}
        </div>
      </div>

      {detail && (
        <aside className="w-96 shrink-0 border-l border-zinc-800 p-5 overflow-auto bg-[#0f1013]">
          <div className="mono text-xs text-zinc-500 mb-1 truncate" title={detail.id}>{detail.id}</div>
          <h2 className="text-lg font-semibold leading-snug mb-2">{detail.message}</h2>
          <div className="text-sm text-zinc-400 mb-4">
            {detail.author} on <span style={{ color: branchColor(detail.branch) }}>{detail.branch}</span>, {ago(detail.created_at)}
            {detail.parents.length > 1 && <span className="ml-1 text-zinc-500">(merge)</span>}
          </div>
          {detail.summary && <p className="text-sm bg-zinc-900 rounded-md p-3 mb-4 border border-zinc-800">{detail.summary}</p>}
          {detail.timeline_view && <MiniTimeline tl={detail.timeline_view} />}
          <div className="flex flex-wrap gap-2 mb-5">
            <button className={btnPrimary} onClick={() => go({ name: 'review', rev: detail.id })}>Review</button>
            {detail.parents[0] && <button className={btn} onClick={() => go({ name: 'diff', a: detail.parents[0], b: detail.id })}>Diff with parent</button>}
          </div>
          <div className="text-[11px] uppercase tracking-wider text-zinc-500 mb-2">Open in your editor</div>
          <div className="flex flex-wrap gap-2 mb-2">
            <button className={btn} onClick={() => save('fcpxml')}>Download for Final Cut</button>
            <button className={btn} onClick={() => save('premiere')}>Premiere XML</button>
            <button className={btn} onClick={() => save('edl')}>EDL</button>
          </div>
          <p className="text-xs text-zinc-500 mb-5">Import it into your editor. It opens as a new project next to your original.</p>
          <div className="text-[11px] uppercase tracking-wider text-zinc-500 mb-2">Approve</div>
          <div className="flex gap-2 mb-5">
            <input value={note} onChange={e => setNote(e.target.value)} placeholder="Note (optional)" className="flex-1 bg-zinc-900 border border-zinc-800 rounded-md px-2 py-1.5 text-sm" />
            <button className={btn} onClick={approve}>Approve</button>
          </div>
          <div className="text-[11px] uppercase tracking-wider text-zinc-500 mb-2">New branch from here</div>
          <div className="flex gap-2">
            <input value={newBranch} onChange={e => setNewBranch(e.target.value)} placeholder="e.g. clean-cut" className="flex-1 bg-zinc-900 border border-zinc-800 rounded-md px-2 py-1.5 text-sm" />
            <button className={btn} onClick={makeBranch}>Create</button>
          </div>
          {msg && <p className="mt-3 text-sm text-zinc-400">{msg}</p>}
        </aside>
      )}
    </div>
  )
}

function MiniTimeline({ tl }: { tl: TimelineView }) {
  const dur = Math.max(tl.dur, 1)
  return (
    <div className="mb-4 rounded-md border border-zinc-800 p-2 bg-[#101114]">
      <div className="text-[11px] text-zinc-500 mb-1">{tl.name} . {(tl.dur / tl.rate / 60).toFixed(1)} min . {tl.tracks.reduce((n, t) => n + t.items.filter(i => i.kind === 'clip').length, 0)} clips</div>
      {tl.tracks.map(t => (
        <div key={t.id} className="relative h-2 my-1 rounded-sm bg-zinc-900">
          {t.items.filter(i => i.kind === 'clip').map(i => (
            <div key={i.id} className="absolute top-0 h-full" style={{ left: `${(i.at / dur) * 100}%`, width: `${Math.max((i.dur / dur) * 100, 0.15)}%`, background: roleColor(t.role) }} />
          ))}
        </div>
      ))}
    </div>
  )
}

function DiffPage({ repo, a, b, branches, commits, go }: { repo: string; a: string; b: string; branches: string[]; commits: Commit[]; go: (v: View) => void }) {
  const [data, setData] = useState<{ ops: Op[]; summary: string; before: TimelineView; after: TimelineView } | null>(null)
  const [focus, setFocus] = useState<string | null>(null)
  const [err, setErr] = useState('')
  useEffect(() => {
    setData(null)
    api<typeof data>(`/repos/${repo}/diff?a=${a}&b=${b}`).then(d => {
      setData(d); setErr('')
      const first = d?.ops.find(o => o.clip)
      if (d && d.ops.length <= 5 && first) setFocus(first.clip) // few changes: jump straight to them
    }).catch(e => setErr(e.message))
  }, [repo, a, b])

  const options = [...branches.map(x => ({ v: x, label: x })), ...commits.slice(0, 100).map(c => ({ v: c.id, label: `${short(c.id)} ${c.message.slice(0, 40)}` }))]
  const pick = (v: string, which: 'a' | 'b') => go({ name: 'diff', a: which === 'a' ? v : a, b: which === 'b' ? v : b })
  const sel = (v: string, which: 'a' | 'b') => (
    <select value={options.some(o => o.v === v) ? v : ''} onChange={e => pick(e.target.value, which)} className="bg-zinc-900 border border-zinc-800 rounded-md px-2 py-1.5 text-sm max-w-72">
      {!options.some(o => o.v === v) && <option value="">{short(v)}</option>}
      {options.map(o => <option key={o.v} value={o.v}>{o.label}</option>)}
    </select>
  )

  return (
    <div className="flex-1 min-h-0 flex flex-col p-5">
      <div className="flex items-center gap-2 mb-3 text-sm">
        <span className="text-zinc-400">Compare</span>{sel(a, 'a')}<span className="text-zinc-500">to</span>{sel(b, 'b')}
        <button className={`${btn} ml-auto`} onClick={() => go({ name: 'review', rev: b })}>Review this version</button>
      </div>
      {err && <p className="text-red-300 text-sm">{err}</p>}
      {!data ? !err && <p className="text-zinc-500 text-sm">Computing diff...</p> : (
        <>
          <p className="text-base mb-3"><b>{data.ops.length} change{data.ops.length === 1 ? '' : 's'}.</b> <span className="text-zinc-300">{data.summary}</span></p>
          <div className="flex-1 min-h-0 flex gap-4">
            <div className="flex-1 min-w-0 flex flex-col"><Lanes before={data.before} after={data.after} ops={data.ops} focus={focus} onFocus={setFocus} /></div>
            <OpList ops={data.ops} rate={data.after.rate} focus={focus} onFocus={setFocus} />
          </div>
        </>
      )}
    </div>
  )
}

export function OpList({ ops, rate, focus, onFocus }: { ops: Op[]; rate: number; focus: string | null; onFocus: (c: string) => void }) {
  return (
    <div className="w-80 shrink-0 overflow-auto border border-zinc-800 rounded-lg bg-[#0f1013]">
      {ops.length === 0 && <p className="p-3 text-sm text-zinc-500">No changes.</p>}
      {ops.map((o, i) => (
        <button key={i} onClick={() => o.clip && onFocus(o.clip)}
          className={`w-full text-left px-3 py-2 border-b border-zinc-800/70 flex gap-2 items-start text-sm ${focus && focus === o.clip ? 'bg-zinc-800' : 'hover:bg-zinc-900'}`}>
          <span className="mt-1.5 w-2 h-2 rounded-sm shrink-0" style={{ background: OP_STYLE[o.op]?.color ?? '#71717a' }} />
          <span className="flex-1">{opText(o, rate)}</span>
          {o.at !== undefined && <span className="mono text-[11px] text-zinc-500 mt-0.5">{(o.at / rate).toFixed(1)}s</span>}
        </button>
      ))}
    </div>
  )
}
