import { useEffect, useState } from 'react'
import { api, branchColor, short, type Commit, type Conflict, type Op, type TimelineView } from './api'
import { btn, btnPrimary, OpList } from './App'
import Lanes from './Lanes'

type Preview = {
  status: 'up_to_date' | 'fast_forward' | 'clean' | 'conflicts'
  conflicts: Conflict[]; ops: Op[]; summary: string; after?: TimelineView; head?: string; ours?: string
}

const DOMAIN_LABEL: Record<string, string> = {
  edit: 'Edit (trim, media, position)', color: 'Color grade', audio_gain_db: 'Audio gain', effects: 'Effects',
  speed: 'Speed', markers: 'Markers', meta: 'Metadata', exists: 'Deleted on one side', position: 'Order on the track', track: 'Track removed',
  resource: 'Media or compound clip',
}

function show(domain: string, v: any, rate: number): string {
  if (v === null || v === undefined) return 'none'
  if (domain === 'edit' && typeof v === 'object') return `${v.name}: in ${(v.in / rate).toFixed(2)}s, length ${(v.dur / rate).toFixed(2)}s`
  if (domain === 'audio_gain_db') return `${v} dB`
  return typeof v === 'object' ? JSON.stringify(v) : String(v)
}

export default function MergeView({ repo, branches, onMerged }: { repo: string; branches: string[]; onMerged: () => void }) {
  const [into, setInto] = useState('main')
  const [source, setSource] = useState(branches.includes('sound-fix') ? 'sound-fix' : branches.find(b => b !== 'main') ?? '')
  const [choices, setChoices] = useState<Record<string, string>>({})
  const [preview, setPreview] = useState<Preview | null>(null)
  const [ours, setOurs] = useState<TimelineView | null>(null)
  const [focus, setFocus] = useState<string | null>(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => { setChoices({}) }, [into, source])
  useEffect(() => {
    if (!source || into === source) { setPreview(null); return }
    setErr('')
    api<Preview>(`/repos/${repo}/merge`, { body: { into, source, choices } }).then(setPreview).catch(e => setErr(e.message))
    api<Commit>(`/repos/${repo}/commits/${into}`).then(c => setOurs(c.timeline_view ?? null)).catch(() => setOurs(null))
  }, [repo, into, source, choices])

  async function commit() {
    setBusy(true)
    try {
      await api(`/repos/${repo}/merge`, { body: { into, source, choices, commit: true } })
      onMerged()
    } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }

  const open = preview?.conflicts.filter(c => !c.resolved).length ?? 0
  const rate = ours?.rate ?? 24
  const sel = (v: string, set: (s: string) => void, label: string) => (
    <select aria-label={label} value={v} onChange={e => set(e.target.value)} className="bg-zinc-900 border border-zinc-800 rounded-md px-2 py-1.5 text-sm" style={{ color: branchColor(v) }}>
      {branches.map(b => <option key={b} value={b}>{b}</option>)}
    </select>
  )

  return (
    <div className="flex-1 min-h-0 flex flex-col p-5 overflow-auto">
      <div className="flex items-center gap-2 mb-4 text-sm">
        <span className="text-zinc-400">Merge</span>{sel(source, setSource, 'Source branch')}
        <span className="text-zinc-400">into</span>{sel(into, setInto, 'Target branch')}
        <button className={`${btnPrimary} ml-auto`} disabled={!preview || open > 0 || preview.status === 'up_to_date' || busy} onClick={commit}>
          {preview?.status === 'fast_forward' ? 'Fast forward' : 'Commit merge'}
        </button>
      </div>
      <p className="text-xs text-zinc-500 mb-4">The merge happens in Cutline. After committing, export the result and import it into your editor as a new sequence.</p>
      {err && <p className="text-red-300 text-sm mb-3">{err}</p>}
      {preview && (
        <>
          <div className={`mb-4 px-4 py-3 rounded-lg border text-sm ${open ? 'bg-amber-950/40 border-amber-800/70' : 'bg-zinc-900 border-zinc-800'}`}>
            {preview.status === 'up_to_date' ? `${into} already has everything from ${source}.`
              : open ? <><b>{open} conflict{open > 1 ? 's' : ''}.</b> Both branches changed the same thing. Pick a side for each.</>
              : <><b>{preview.status === 'fast_forward' ? 'Fast forward.' : 'No conflicts.'}</b> {preview.summary}</>}
          </div>
          {preview.conflicts.map(c => (
            <div key={c.id} className="mb-3 rounded-lg border border-zinc-800 bg-[#0f1013] p-4">
              <div className="flex items-baseline gap-2 mb-3">
                <b className="text-sm">{c.name}</b>
                <span className="text-xs text-zinc-500">{DOMAIN_LABEL[c.domain] ?? c.domain}</span>
                <button className="ml-auto text-xs text-zinc-400 hover:underline" onClick={() => setFocus(c.clip)}>Show on timeline</button>
              </div>
              <div className="grid grid-cols-2 gap-3">
                {(['ours', 'theirs'] as const).map(side => (
                  <button key={side} onClick={() => setChoices({ ...choices, [c.id]: side })}
                    className={`text-left rounded-md border p-3 ${c.resolved === side ? 'border-emerald-500 bg-emerald-950/30' : 'border-zinc-700 hover:bg-zinc-900'}`}>
                    <div className="text-xs text-zinc-400 mb-1">{side === 'ours' ? `Keep ${into}` : `Take ${source}`}{c.resolved === side && ' (chosen)'}</div>
                    <div className="text-sm">{show(c.domain, c[side], rate)}</div>
                  </button>
                ))}
              </div>
              <div className="text-xs text-zinc-500 mt-2">Before both: {show(c.domain, c.base, rate)}</div>
            </div>
          ))}
          {preview.after && ours && preview.status !== 'up_to_date' && (
            <>
              <div className="text-[11px] uppercase tracking-wider text-zinc-500 mt-2 mb-2">Result compared to {into} ({preview.ours ? short(preview.ours) : 'current'})</div>
              <div className="flex gap-4 min-h-80">
                <div className="flex-1 min-w-0 flex flex-col"><Lanes before={ours} after={preview.after} ops={preview.ops} focus={focus} onFocus={setFocus} /></div>
                <OpList ops={preview.ops} rate={rate} focus={focus} onFocus={setFocus} />
              </div>
            </>
          )}
          {preview.status === 'up_to_date' && <button className={btn} onClick={() => setSource(branches.find(b => b !== into && b !== source) ?? source)}>Pick another branch</button>}
        </>
      )}
    </div>
  )
}
