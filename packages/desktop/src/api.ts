export type Item = {
  id: string; kind: 'clip' | 'gap'; name: string; media: string; url: string
  start: number; dur: number; at: number; meta: Record<string, unknown>; markers: { name: string; frame: number }[]
}
export type TrackView = { id: string; name: string; kind: string; role: string; items: Item[]; dur: number }
export type TimelineView = { name: string; rate: number; tracks: TrackView[]; dur: number; markers: { name: string; frame: number }[] }
export type Commit = {
  id: string; parents: string[]; author: string; message: string; created_at: number; branch: string
  summary?: string; timeline_view?: TimelineView
}
export type Op = {
  op: string; track: string | null; clip: string | null; name: string; role?: string
  old: any; new: any; at?: number
}
export type Conflict = { id: string; clip: string; name: string; domain: string; base: any; ours: any; theirs: any; resolved: string | null }
export type Approval = { commit: string; reviewer: string; status: string; note: string; at: number }
export type Comment = {
  id: number; commit: string; clip: string | null; time: number; author: string; text: string
  parent_id: number | null; resolved: boolean; created_at: number; carried: boolean
}

function read(key: string, fallback: string): string {
  try { return localStorage.getItem(key) || fallback } catch { return fallback }
}

export const conf = {
  server: read('cutline.server', 'http://127.0.0.1:8001'),
  user: read('cutline.user', 'jordan'),
  token: read('cutline.token', ''),
}

export function saveConf(next: Partial<typeof conf>) {
  Object.assign(conf, next)
  try {
    for (const [k, v] of Object.entries(conf)) localStorage.setItem(`cutline.${k}`, v)
  } catch { /* storage blocked: settings last for this session only */ }
}

function headers(): Record<string, string> {
  const h: Record<string, string> = { 'Content-Type': 'application/json', 'X-Cutline-User': conf.user }
  if (conf.token) h.Authorization = `Bearer ${conf.token}`
  return h
}

export async function api<T>(path: string, init?: { method?: string; body?: unknown }): Promise<T> {
  const res = await fetch(conf.server.replace(/\/$/, '') + path, {
    method: init?.method || (init?.body === undefined ? 'GET' : 'POST'),
    headers: headers(),
    body: init?.body === undefined ? undefined : JSON.stringify(init.body),
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `${res.status} ${res.statusText}`)
  return data as T
}

/** Sends a file as the raw request body, for uploads too big for JSON. */
export async function upload<T>(path: string, file: File): Promise<T> {
  const h = headers()
  h['Content-Type'] = file.type || 'application/octet-stream'
  const res = await fetch(conf.server.replace(/\/$/, '') + path, { method: 'PUT', headers: h, body: file })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `${res.status} ${res.statusText}`)
  return data as T
}

/** Saves a server file response through the browser's download. Returns the server's notes for the user. */
export async function download(path: string): Promise<{ name: string; notes: string }> {
  const res = await fetch(conf.server.replace(/\/$/, '') + path, { headers: headers() })
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `${res.status} ${res.statusText}`)
  const name = /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') ?? '')?.[1] ?? 'timeline'
  const a = document.createElement('a')
  a.href = URL.createObjectURL(await res.blob())
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 10000)
  return { name, notes: res.headers.get('X-Cutline-Notes') ?? '' }
}

const ROLE_COLORS: Record<string, string> = {
  picture: '#60a5fa', dialog: '#fbbf24', music: '#c084fc', sfx: '#f472b6', audio: '#fbbf24',
  color: '#fb923c', graphics: '#22d3ee', titles: '#22d3ee',
}
export const roleColor = (role: string) => ROLE_COLORS[role] || '#a1a1aa'

export function branchRole(branch: string): string {
  const b = branch.toLowerCase()
  if (b.startsWith('edit')) return 'picture'
  if (b.startsWith('sound') || b.startsWith('audio')) return 'music'
  if (b.startsWith('color')) return 'color'
  if (b.startsWith('graphic') || b.startsWith('gfx')) return 'graphics'
  if (b.startsWith('sponsor')) return 'sfx'
  if (b.startsWith('short')) return 'dialog'
  return 'main'
}
export const branchColor = (branch: string) => branchRole(branch) === 'main' ? '#e4e4e7' : roleColor(branchRole(branch))

export const short = (oid: string) => oid.slice(0, 8)

export function tc(seconds: number, rate = 24): string {
  const f = Math.round(seconds * rate)
  const r = Math.round(rate)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(Math.floor(f / r / 3600))}:${p(Math.floor(f / r / 60) % 60)}:${p(Math.floor(f / r) % 60)}:${p(f % r)}`
}

export function ago(ts: number): string {
  const s = Date.now() / 1000 - ts
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)} min ago`
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`
  return new Date(ts * 1000).toLocaleDateString()
}
