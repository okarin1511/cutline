import { useLayoutEffect, useMemo, useRef, useState } from 'react'
import { roleColor, tc, type Item, type Op, type TimelineView, type TrackView } from './api'

const LABEL_W = 120
const ROW_H = 26

export const OP_STYLE: Record<string, { color: string; label: string }> = {
  clip_added: { color: '#22c55e', label: 'Added' },
  clip_removed: { color: '#ef4444', label: 'Removed' },
  clip_trimmed: { color: '#f59e0b', label: 'Trimmed' },
  clip_moved: { color: '#3b82f6', label: 'Moved' },
  clip_swapped: { color: '#8b5cf6', label: 'Replaced' },
  clip_retimed: { color: '#14b8a6', label: 'Retimed' },
  color_changed: { color: '#fb923c', label: 'Regraded' },
  gain_changed: { color: '#eab308', label: 'Gain' },
  effects_changed: { color: '#ec4899', label: 'Effects' },
  contents_changed: { color: '#06b6d4', label: 'Edited inside' },
  marker_added: { color: '#a1a1aa', label: 'Marker added' },
  marker_removed: { color: '#a1a1aa', label: 'Marker removed' },
  track_added: { color: '#22c55e', label: 'Track added' },
  track_removed: { color: '#ef4444', label: 'Track removed' },
}

export function opText(o: Op, rate: number): string {
  const n = o.name || 'clip'
  switch (o.op) {
    case 'clip_trimmed': {
      const d = (o.old.dur - o.new.dur) / rate
      const edge = o.old.in !== o.new.in && o.old.out !== o.new.out ? 'both edges' : o.old.in !== o.new.in ? 'in point' : 'out point'
      return `${d > 0 ? 'Trimmed' : 'Extended'} ${n} by ${Math.abs(d).toFixed(1)}s (${edge})`
    }
    case 'gain_changed': {
      const d = (o.new ?? 0) - (o.old ?? 0)
      return `${d < 0 ? 'Lowered' : 'Raised'} ${n} ${Math.abs(d)}dB`
    }
    case 'clip_swapped': return `Replaced ${o.old.name || 'clip'} with ${o.new.name || 'clip'}`
    case 'clip_moved': return o.old.track !== o.new.track ? `Moved ${n} to another track` : `Moved ${n}`
    case 'clip_retimed': return `Retimed ${n} to ${o.new ?? 1}x`
    default: return `${OP_STYLE[o.op]?.label ?? o.op} ${n}`
  }
}

function badges(ops: Op[]): string[] {
  const out: string[] = []
  for (const o of ops) {
    if (o.op === 'color_changed') out.push('grade')
    if (o.op === 'gain_changed') out.push(`${(o.new ?? 0) - (o.old ?? 0) > 0 ? '+' : ''}${(o.new ?? 0) - (o.old ?? 0)}dB`)
    if (o.op === 'effects_changed') out.push('fx')
    if (o.op === 'clip_retimed') out.push(`${o.new ?? 1}x`)
    if (o.op === 'clip_swapped') out.push('swap')
    if (o.op.startsWith('marker')) out.push('marker')
  }
  return out
}

type Props = {
  before: TimelineView | null
  after: TimelineView
  ops: Op[]
  focus?: string | null
  onFocus?: (clip: string) => void
  playhead?: number // seconds
}

export default function Lanes({ before, after, ops, focus, onFocus, playhead }: Props) {
  const scroller = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(1000)
  const [zoom, setZoom] = useState<number | null>(null) // px per second; null = fit
  const rate = after.rate
  const dur = Math.max(after.dur, before?.dur ?? 0) / rate
  const fit = Math.max((width - LABEL_W - 24) / Math.max(dur, 1), 0.2)
  const pps = zoom ?? fit
  const px = (frames: number) => (frames / rate) * pps

  useLayoutEffect(() => {
    const el = scroller.current
    if (!el) return
    const ro = new ResizeObserver(() => setWidth(el.clientWidth))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const byClip = useMemo(() => {
    const m = new Map<string, Op[]>()
    for (const o of ops) if (o.clip) m.set(o.clip, [...(m.get(o.clip) ?? []), o])
    return m
  }, [ops])

  const beforeTracks = new Map((before?.tracks ?? []).map(t => [t.id, t]))
  const tracks: { id: string; now?: TrackView; was?: TrackView }[] = after.tracks.map(t => ({ id: t.id, now: t, was: beforeTracks.get(t.id) }))
  for (const t of before?.tracks ?? []) if (!after.tracks.some(a => a.id === t.id)) tracks.push({ id: t.id, was: t })

  // jump to the focused clip: zoom in so it is readable, then center it once the zoomed lanes are laid out
  const target = useRef<{ at: number; z: number } | null>(null)
  useLayoutEffect(() => {
    if (!focus) return
    const item = [...after.tracks, ...(before?.tracks ?? [])].flatMap(t => t.items).find(i => i.id === focus)
    if (!item) return
    const z = Math.max(pps, 14)
    target.current = { at: item.at / rate, z }
    if (z !== pps) setZoom(z)
  }, [focus]) // eslint-disable-line react-hooks/exhaustive-deps
  useLayoutEffect(() => {
    const t = target.current, el = scroller.current
    if (!t || !el || t.z !== pps) return
    target.current = null
    el.scrollTo({ left: Math.max(t.at * pps - el.clientWidth / 2 + LABEL_W, 0), behavior: 'smooth' })
  }, [focus, pps])

  const step = [1, 2, 5, 10, 15, 30, 60, 120, 300].find(s => s * pps >= 70) ?? 600
  const ticks = Array.from({ length: Math.floor(dur / step) + 1 }, (_, i) => i * step)
  const inner = dur * pps + 24

  return (
    <div className="flex flex-col min-h-0">
      <div className="flex items-center gap-4 px-1 pb-2 text-xs text-zinc-400">
        {before && ['clip_added', 'clip_removed', 'clip_trimmed', 'clip_moved', 'clip_swapped'].map(k => (
          <span key={k} className="flex items-center gap-1.5">
            <span className="inline-block w-2.5 h-2.5 rounded-sm" style={{ background: OP_STYLE[k].color }} />
            {OP_STYLE[k].label}
          </span>
        ))}
        {before && <span className="flex items-center gap-1.5"><span className="px-1 rounded bg-zinc-700 text-[10px] text-zinc-200">grade</span>Badges</span>}
        <span className="ml-auto flex items-center gap-2">
          Zoom
          <input type="range" min={Math.log(fit)} max={Math.log(60)} step={0.01} value={Math.log(pps)}
            onChange={e => setZoom(Math.exp(+e.target.value))} className="w-36 accent-zinc-300" aria-label="Zoom" />
          <button onClick={() => setZoom(null)} className="px-2 py-0.5 rounded border border-zinc-700 hover:bg-zinc-800">Fit</button>
        </span>
      </div>
      <div ref={scroller} className="overflow-auto border border-zinc-800 rounded-lg bg-[#101114]">
        <div style={{ width: inner + LABEL_W }} className="relative">
          <div className="flex sticky top-0 z-20 bg-[#101114] border-b border-zinc-800 h-6">
            <div style={{ width: LABEL_W }} className="sticky left-0 z-30 bg-[#101114] shrink-0" />
            <div className="relative" style={{ width: inner }}>
              {ticks.map(t => (
                <div key={t} className="absolute top-0 h-full border-l border-zinc-800 pl-1 text-[10px] text-zinc-500 mono" style={{ left: t * pps }}>
                  {tc(t, rate).slice(0, 8)}
                </div>
              ))}
            </div>
          </div>
          {tracks.map(({ id, now, was }) => {
            const meta = now ?? was!
            const rows: [string, TrackView | undefined][] = before ? [['was', was], ['now', now]] : [['', now]]
            return (
              <div key={id} className="flex border-b border-zinc-800/80">
                <div style={{ width: LABEL_W }} className="sticky left-0 z-10 bg-[#14161a] shrink-0 border-r border-zinc-800 px-2 py-1 flex flex-col justify-center">
                  <div className="flex items-center gap-1.5 text-xs font-medium">
                    <span className="w-1.5 h-4 rounded-sm" style={{ background: roleColor(meta.role) }} />
                    <span className="truncate">{meta.name}</span>
                  </div>
                  <div className="text-[10px] text-zinc-500 pl-3">{!now ? 'track removed' : !was && before ? 'track added' : meta.role}</div>
                </div>
                <div className="relative" style={{ width: inner, height: rows.length * ROW_H + 4 }}>
                  {rows.map(([label, t], r) => (
                    <div key={label || 'only'} className="absolute left-0 right-0" style={{ top: 2 + r * ROW_H, height: ROW_H - 4 }}>
                      {label && <span className="absolute -left-0 top-0 text-[9px] uppercase tracking-wider text-zinc-600 pl-1 pointer-events-none" style={{ zIndex: 1 }}>{label}</span>}
                      {t?.items.filter(i => i.kind === 'clip').map(i => (
                        <Clip key={i.id} item={i} row={label} ops={byClip.get(i.id) ?? []} left={px(i.at)} width={px(i.dur)}
                          pps={pps} rate={rate} focused={focus === i.id} onClick={() => onFocus?.(i.id)} />
                      ))}
                    </div>
                  ))}
                  {before && was && now && <MoveArrows was={was} now={now} byClip={byClip} px={px} />}
                </div>
              </div>
            )
          })}
          {playhead !== undefined && (
            <div className="absolute top-0 bottom-0 w-px bg-red-500 z-20 pointer-events-none" style={{ left: LABEL_W + playhead * pps }} />
          )}
        </div>
      </div>
    </div>
  )
}

function Clip({ item, row, ops, left, width, pps, rate, focused, onClick }: {
  item: Item; row: string; ops: Op[]; left: number; width: number; pps: number; rate: number; focused: boolean; onClick: () => void
}) {
  const kinds = new Set(ops.map(o => o.op))
  let bg = '#2a2d35', border = '#3a3e48', dashed = false
  if (row === 'was') {
    if (kinds.has('clip_removed')) [bg, border] = ['#ef444499', '#ef4444']
    else if (kinds.has('clip_moved')) [bg, border, dashed] = ['#1e293b', '#3b82f6', true]
    else if (ops.length) bg = '#30333b'
  } else {
    if (kinds.has('clip_added')) [bg, border] = ['#22c55e99', '#22c55e']
    else if (kinds.has('clip_swapped')) [bg, border] = ['#8b5cf699', '#8b5cf6']
    else if (kinds.has('clip_moved')) [bg, border] = ['#3b82f699', '#3b82f6']
    else if (kinds.has('clip_trimmed')) [bg, border] = ['#f59e0b88', '#f59e0b']
  }
  const trim = row !== 'was' ? ops.find(o => o.op === 'clip_trimmed') : undefined
  const tags = row === 'was' ? [] : badges(ops)
  return (
    <>
      {trim && (
        <div className="absolute top-0 h-full rounded-sm border border-dashed border-amber-400/80 pointer-events-none"
          style={{ left: left - ((trim.new.in - trim.old.in) / rate) * pps, width: Math.max((trim.old.dur / rate) * pps, 1) }} />
      )}
      <button onClick={onClick} title={`${item.name}\n${tc(item.at / rate, rate)}  ${(item.dur / rate).toFixed(2)}s${ops.length ? '\n' + ops.map(o => opText(o, rate)).join('\n') : ''}`}
        className={`absolute top-0 h-full rounded-sm overflow-hidden text-left text-[10px] leading-none px-1 flex items-center gap-1 ${focused ? 'ring-2 ring-white z-10' : ''}`}
        style={{ left, width: Math.max(width, 1), background: bg, border: `1px ${dashed ? 'dashed' : 'solid'} ${border}` }}>
        {width > 50 && <span className="truncate text-zinc-200/90">{item.name}</span>}
        {tags.length > 0 && (width > 24
          ? tags.map(t => <span key={t} className="shrink-0 px-1 py-0.5 rounded bg-black/50 text-zinc-100 text-[9px]">{t}</span>)
          : <span className="w-1.5 h-1.5 rounded-full bg-white shrink-0" />)}
      </button>
    </>
  )
}

function MoveArrows({ was, now, byClip, px }: { was: TrackView; now: TrackView; byClip: Map<string, Op[]>; px: (f: number) => number }) {
  const lines = now.items.flatMap(i => {
    if (!byClip.get(i.id)?.some(o => o.op === 'clip_moved')) return []
    const old = was.items.find(w => w.id === i.id)
    return old ? [{ id: i.id, x1: px(old.at + old.dur / 2), x2: px(i.at + i.dur / 2) }] : []
  })
  if (!lines.length) return null
  return (
    <svg className="absolute inset-0 pointer-events-none overflow-visible" width="100%" height="100%">
      <defs>
        <marker id={`ah-${now.id}`} markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto">
          <path d="M0,0 L8,4 L0,8 z" fill="#93c5fd" />
        </marker>
      </defs>
      {lines.map(l => (
        <line key={l.id} x1={l.x1} y1={ROW_H / 2} x2={l.x2} y2={ROW_H + ROW_H / 2 - 2} stroke="#93c5fd" strokeWidth="1.5" markerEnd={`url(#ah-${now.id})`} />
      ))}
    </svg>
  )
}
