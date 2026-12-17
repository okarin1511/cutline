import { useState } from 'react'
import { api } from './api'
import { btn, btnPrimary } from './App'

export type Picked = { name: string; text: string }
export type Imported = { status: 'committed' | 'unchanged'; branch: string; head: string; summary?: string }

const TIMELINE = /\.(fcpxml|xml|edl|otio)$/i

export async function readFile(file: File): Promise<Picked> {
  if (!TIMELINE.test(file.name)) throw new Error(`${file.name} is not a timeline export. In Final Cut, use File > Export XML.`)
  return { name: file.name, text: await file.text() }
}

// Final Cut exports .fcpxmld bundles by default. They are folders; the timeline is Info.fcpxml inside.
export async function readDrop(dt: DataTransfer): Promise<Picked> {
  const entry = dt.items[0]?.webkitGetAsEntry?.()
  if (entry?.isDirectory && /\.fcpxmld$/i.test(entry.name)) {
    const dir = entry as FileSystemDirectoryEntry
    const kids = await new Promise<FileSystemEntry[]>((ok, fail) => dir.createReader().readEntries(ok, fail))
    const info = kids.find(k => k.name === 'Info.fcpxml') as FileSystemFileEntry | undefined
    if (!info) throw new Error(`${entry.name} has no Info.fcpxml inside. Export it again from Final Cut.`)
    const file = await new Promise<File>((ok, fail) => info.file(ok, fail))
    return { name: entry.name, text: await file.text() }
  }
  if (!dt.files[0]) throw new Error('Nothing to import.')
  return readFile(dt.files[0])
}

const field = 'w-full bg-zinc-900 border border-zinc-800 rounded-md px-2 py-1.5 text-sm'
const slug = (s: string) => s.replace(/\.[^.]+$/, '').toLowerCase().replace(/[^a-z0-9._-]+/g, '-').replace(/^-+|-+$/g, '') || 'project'

export default function ImportPanel({ picked, repo, repos, branches, branch, onDone, onCancel }: {
  picked: Picked; repo: string; repos: string[]; branches: string[]; branch: string
  onDone: (repo: string, r: Imported) => void; onCancel: () => void
}) {
  const [project, setProject] = useState(repo || slug(picked.name))
  const [target, setTarget] = useState(branch)
  const [newName, setNewName] = useState('')
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const isNew = !repos.includes(project)
  const into = isNew ? 'main' : target === '+new' ? newName.trim() : target

  async function go() {
    setBusy(true); setErr('')
    try {
      const r = await api<Imported>(`/repos/${encodeURIComponent(project)}/snapshots`, {
        body: { filename: picked.name, content: picked.text, branch: into, message, from: !isNew && target === '+new' ? branch : undefined },
      })
      onDone(project, r)
    } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }

  return (
    <div className="fixed inset-0 z-50 bg-black/60 flex items-center justify-center p-6" onClick={onCancel}>
      <div className="w-full max-w-lg rounded-xl border border-zinc-800 bg-[#121317] p-5" onClick={e => e.stopPropagation()}>
        <h2 className="text-lg font-semibold">Save a new version</h2>
        <p className="text-sm text-zinc-400 mt-1 mb-4 truncate">From <span className="text-zinc-200">{picked.name}</span>. Only the timeline is uploaded, never your footage.</p>
        <div className="grid grid-cols-[110px_1fr] gap-3 items-center text-sm">
          <label htmlFor="imp-proj">Project</label>
          <div>
            <input id="imp-proj" list="imp-repos" className={field} value={project} onChange={e => setProject(e.target.value)} />
            <datalist id="imp-repos">{repos.map(r => <option key={r} value={r} />)}</datalist>
          </div>
          <label htmlFor="imp-branch">Branch</label>
          {isNew ? <span className="text-zinc-400">main <span className="text-zinc-500">(new project)</span></span> : (
            <div className="flex gap-2">
              <select id="imp-branch" className={field} value={target} onChange={e => setTarget(e.target.value)}>
                {branches.map(b => <option key={b} value={b}>{b}</option>)}
                <option value="+new">New branch from {branch}...</option>
              </select>
              {target === '+new' && <input aria-label="New branch name" autoFocus className={field} placeholder="e.g. sound" value={newName} onChange={e => setNewName(e.target.value)} />}
            </div>
          )}
          <label htmlFor="imp-msg">What changed</label>
          <input id="imp-msg" className={field} value={message} onChange={e => setMessage(e.target.value)} placeholder={`Imported ${picked.name}`}
            onKeyDown={e => { if (e.key === 'Enter' && into) go() }} />
        </div>
        {err && <p className="text-sm text-red-300 mt-3">{err}</p>}
        <div className="flex justify-end gap-2 mt-5">
          <button className={btn} onClick={onCancel}>Cancel</button>
          <button className={btnPrimary} onClick={go} disabled={busy || !into || !project.trim()}>{busy ? 'Saving...' : 'Save version'}</button>
        </div>
      </div>
    </div>
  )
}
