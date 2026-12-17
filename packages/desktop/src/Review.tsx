import { useEffect, useMemo, useRef, useState } from 'react'
import { api, conf, short, tc, upload, type Comment, type Commit } from './api'
import { btn, btnPrimary } from './App'
import Lanes from './Lanes'

type Shared = { reviewer: string; commit: Commit; proxy: string | null; comments: Comment[]; approval: { status: string } | null }

// With `share`, this is the page a sponsor opens from a review link: one version, their own threads, no login.
export default function Review({ repo, rev, reload, share }: { repo: string; rev: string; reload: () => Promise<void>; share?: string }) {
  const [commit, setCommit] = useState<Commit | null>(null)
  const [proxy, setProxy] = useState<string | null | undefined>(undefined)
  const [comments, setComments] = useState<Comment[]>([])
  const [t, setT] = useState(0)
  const [text, setText] = useState('')
  const [reply, setReply] = useState<Record<number, string>>({})
  const [showResolved, setShowResolved] = useState(false)
  const [msg, setMsg] = useState('')
  const [shared, setShared] = useState<Shared | null>(null)
  const [reviewer, setReviewer] = useState('')
  const [link, setLink] = useState('')
  const [uploading, setUploading] = useState(false)
  const video = useRef<HTMLVideoElement>(null)

  const loadShared = () => api<Shared>(`/share/${share}`).then(d => {
    setShared(d); setCommit(d.commit); setProxy(d.proxy); setComments(d.comments)
  }).catch(e => setMsg(e.message))
  const loadComments = () => share ? loadShared()
    : api<Comment[]>(`/repos/${repo}/commits/${rev}/comments`).then(setComments).catch(e => setMsg(e.message))

  useEffect(() => {
    if (share) { loadShared(); return }
    setCommit(null)
    api<Commit>(`/repos/${repo}/commits/${rev}`).then(setCommit).catch(e => setMsg(e.message))
    api<{ url: string | null }>(`/repos/${repo}/commits/${rev}/proxy`).then(p => setProxy(p.url)).catch(() => setProxy(null))
    loadComments()
  }, [repo, rev, share]) // eslint-disable-line react-hooks/exhaustive-deps

  const tl = commit?.timeline_view
  const rate = tl?.rate ?? 24
  const dur = tl ? tl.dur / rate : 1
  const under = useMemo(() => {
    const f = t * rate
    return tl?.tracks.find(x => x.role === 'picture')?.items.find(i => i.kind === 'clip' && i.at <= f && f < i.at + i.dur)
  }, [tl, t, rate])

  const seek = (s: number) => {
    const v = Math.min(Math.max(s, 0), dur)
    setT(v)
    if (video.current) video.current.currentTime = v
  }

  async function post(body: { text: string; parent_id?: number; time?: number }) {
    if (!body.text.trim()) return
    await api(share ? `/share/${share}/comments` : `/repos/${repo}/comments`, { body: { commit: rev, time: t, ...body } })
    await loadComments()
  }

  async function approve(status = 'approved') {
    try {
      if (share) {
        await api(`/share/${share}/approve`, { body: { status } })
        setMsg(status === 'approved' ? 'Approved. The team will see it in Cutline.' : 'Changes requested. Add details as comments.')
        return loadShared()
      }
      await api(`/repos/${repo}/approvals`, { body: { commit: rev, note: 'Approved in review' } })
      setMsg(`Approved ${short(rev)} as ${conf.user}`)
      await reload()
    } catch (e) { setMsg((e as Error).message) }
  }

  async function uploadRender(file: File) {
    setUploading(true); setMsg('')
    try {
      await upload(`/repos/${repo}/commits/${rev}/proxy`, file)
      const p = await api<{ url: string | null }>(`/repos/${repo}/commits/${rev}/proxy`)
      setProxy(p.url)
      setMsg(`Render uploaded. Reviewers see it on this version and later ones until they get their own.`)
    } catch (e) { setMsg((e as Error).message) } finally { setUploading(false) }
  }

  async function createLink() {
    try {
      const r = await api<{ url: string }>(`/repos/${repo}/shares`, { body: { commit: rev, reviewer } })
      setLink(r.url)
      await navigator.clipboard?.writeText(r.url).catch(() => {})
    } catch (e) { setMsg((e as Error).message) }
  }

  const roots = comments.filter(c => !c.parent_id && (showResolved || !c.resolved))
  const kids = (id: number) => comments.filter(c => c.parent_id === id)

  return (
    <div className="flex-1 min-h-0 min-w-0 flex">
      <div className="flex-1 min-w-0 flex flex-col p-5 gap-3 overflow-auto">
        <div className="flex items-center gap-3">
          <div className="min-w-0">
            <div className="mono text-xs text-zinc-500">
              {share ? `Reviewing as ${shared?.reviewer ?? '...'}` : `${short(rev)} on ${commit?.branch}`}
              {shared?.approval && ` · you ${shared.approval.status === 'approved' ? 'approved this version' : 'requested changes'}`}
            </div>
            <h2 className="text-lg font-semibold truncate">{commit?.message ?? 'Loading...'}</h2>
          </div>
          {share && <button className={`${btn} ml-auto`} onClick={() => approve('changes_requested')}>Request changes</button>}
          <button className={`${btnPrimary} ${share ? '' : 'ml-auto'}`} onClick={() => approve()}>Approve this version</button>
        </div>
        {!share && (
          <div className="flex items-center gap-2 text-sm">
            <input value={reviewer} onChange={e => setReviewer(e.target.value)} placeholder="Reviewer name, for example dbrand"
              className="w-64 bg-zinc-900 border border-zinc-800 rounded-md px-2 py-1" />
            <button className={btn} onClick={createLink} disabled={!reviewer.trim()}>Create review link</button>
            <label className={`${btn} cursor-pointer ${link ? '' : 'ml-auto'}`}>
              {uploading ? 'Uploading...' : 'Upload render'}
              <input type="file" accept="video/mp4,video/quicktime,.mp4,.mov,.m4v" hidden disabled={uploading}
                onChange={e => { const f = e.target.files?.[0]; e.target.value = ''; if (f) uploadRender(f) }} />
            </label>
            {link && <input readOnly value={link} onFocus={e => e.currentTarget.select()} className="flex-1 mono text-xs bg-zinc-900 border border-zinc-800 rounded-md px-2 py-1" title="Copied. Anyone with this link can view this version, comment and approve." />}
          </div>
        )}
        {msg && <p className="text-sm text-emerald-300">{msg}</p>}
        <div className="rounded-lg overflow-hidden bg-black border border-zinc-800 aspect-video max-h-[46vh] flex items-center justify-center">
          {proxy ? (
            <video ref={video} src={proxy} controls className="w-full h-full" onTimeUpdate={e => setT(e.currentTarget.currentTime)} />
          ) : (
            <p className="text-sm text-zinc-500 p-6 text-center">{proxy === undefined ? 'Loading proxy...' : share ? 'No video for this version yet. Comments still work on the timeline below.' : 'No render for this version yet. Export an H.264 from your editor and use Upload render.'}</p>
          )}
        </div>
        <div>
          <div className="flex justify-between text-xs text-zinc-400 mb-1 mono">
            <span>{tc(t, rate)}</span>
            <span className="text-zinc-500 truncate mx-3">{under?.name}</span>
            <span>{tc(dur, rate)}</span>
          </div>
          <div className="relative h-8 rounded-md bg-zinc-900 border border-zinc-800 cursor-pointer"
            onClick={e => { const r = e.currentTarget.getBoundingClientRect(); seek(((e.clientX - r.left) / r.width) * dur) }}>
            <div className="absolute top-0 bottom-0 left-0 bg-zinc-700/50 rounded-l-md" style={{ width: `${(t / dur) * 100}%` }} />
            {comments.filter(c => !c.parent_id).map(c => (
              <button key={c.id} title={`${c.author}: ${c.text}`} onClick={e => { e.stopPropagation(); seek(c.time) }}
                className={`absolute -top-1 w-3 h-3 -ml-1.5 rotate-45 rounded-sm ${c.resolved ? 'bg-zinc-500' : 'bg-amber-400'}`} style={{ left: `${(c.time / dur) * 100}%` }} />
            ))}
            <div className="absolute top-0 bottom-0 w-0.5 bg-red-500" style={{ left: `${(t / dur) * 100}%` }} />
          </div>
        </div>
        {tl && <Lanes before={null} after={tl} ops={[]} playhead={t} focus={under?.id ?? null}
          onFocus={id => { const i = tl.tracks.flatMap(x => x.items).find(x => x.id === id); if (i) seek(i.at / rate) }} />}
      </div>

      <aside className="w-96 shrink-0 border-l border-zinc-800 flex flex-col bg-[#0f1013]">
        <div className="p-4 border-b border-zinc-800">
          <textarea value={text} onChange={e => setText(e.target.value)} rows={3} placeholder={`Comment at ${tc(t, rate)}`}
            className="w-full bg-zinc-900 border border-zinc-800 rounded-md px-2 py-1.5 text-sm resize-none"
            onKeyDown={e => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { post({ text }); setText('') } }} />
          <div className="flex items-center mt-2">
            <label className="text-xs text-zinc-400 flex items-center gap-1.5">
              <input type="checkbox" checked={showResolved} onChange={e => setShowResolved(e.target.checked)} /> Show resolved
            </label>
            <button className={`${btn} ml-auto`} onClick={() => { post({ text }); setText('') }}>Comment</button>
          </div>
        </div>
        <div className="flex-1 overflow-auto">
          {roots.length === 0 && <p className="p-4 text-sm text-zinc-500">No comments on this version.</p>}
          {roots.map(c => (
            <div key={c.id} className={`p-4 border-b border-zinc-800/70 ${c.resolved ? 'opacity-60' : ''}`}>
              <div className="flex items-center gap-2 text-xs mb-1">
                <button className="mono text-amber-300 hover:underline" onClick={() => seek(c.time)}>{tc(c.time, rate)}</button>
                <span className="text-zinc-300 font-medium">{c.author}</span>
                {c.carried && <span className="text-zinc-500" title="Made on an earlier version; the clip it points at is still in this cut">from {short(c.commit)}</span>}
                {!share && <label className="ml-auto flex items-center gap-1 text-zinc-400">
                  <input type="checkbox" checked={c.resolved} onChange={async e => { await api(`/comments/${c.id}`, { method: 'PATCH', body: { resolved: e.target.checked } }); loadComments() }} />
                  Resolved
                </label>}
              </div>
              <p className="text-sm whitespace-pre-wrap">{c.text}</p>
              {kids(c.id).map(k => (
                <div key={k.id} className="mt-2 ml-3 pl-3 border-l border-zinc-700 text-sm">
                  <span className="text-xs text-zinc-400 font-medium">{k.author}</span>
                  <p className="whitespace-pre-wrap">{k.text}</p>
                </div>
              ))}
              <div className="mt-2 ml-3 flex gap-2">
                <input value={reply[c.id] ?? ''} onChange={e => setReply({ ...reply, [c.id]: e.target.value })} placeholder="Reply"
                  className="flex-1 bg-zinc-900 border border-zinc-800 rounded-md px-2 py-1 text-xs"
                  onKeyDown={e => { if (e.key === 'Enter') { post({ text: reply[c.id] ?? '', parent_id: c.id, time: c.time }); setReply({ ...reply, [c.id]: '' }) } }} />
              </div>
            </div>
          ))}
        </div>
      </aside>
    </div>
  )
}
