import { useEffect, useState } from 'react'
import { api, conf, saveConf } from './api'
import { btn, btnPrimary } from './App'

type StorageCfg = { endpoint: string; public_endpoint: string; bucket: string; key: string; secret: string; region: string; managed: boolean; mode?: string }
const EMPTY: StorageCfg = { endpoint: '', public_endpoint: '', bucket: '', key: '', secret: '', region: 'auto', managed: false }

const field = 'w-full bg-zinc-900 border border-zinc-800 rounded-md px-2 py-1.5 text-sm'

export default function Settings({ onSaved, onSeed, busy }: { onSaved: () => void; onSeed: () => void; busy: boolean }) {
  const [server, setServer] = useState(conf.server)
  const [user, setUser] = useState(conf.user)
  const [token, setToken] = useState(conf.token)
  const [st, setSt] = useState<StorageCfg>(EMPTY)
  const [msg, setMsg] = useState('')
  const [test, setTest] = useState<{ ok: boolean; message: string } | null>(null)

  useEffect(() => { api<StorageCfg>('/settings/storage').then(s => setSt({ ...EMPTY, ...s })).catch(() => {}) }, [])

  const set = (k: keyof StorageCfg) => (e: React.ChangeEvent<HTMLInputElement>) => setSt({ ...st, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })

  return (
    <div className="p-6 max-w-2xl overflow-auto">
      <h1 className="text-xl font-semibold mb-6">Settings</h1>

      <section className="mb-8">
        <h2 className="text-sm font-semibold mb-3">Server</h2>
        <div className="grid grid-cols-[140px_1fr] gap-3 items-center text-sm">
          <label htmlFor="srv">Server URL</label><input id="srv" className={field} value={server} onChange={e => setServer(e.target.value)} />
          <label htmlFor="usr">Your name</label><input id="usr" className={field} value={user} onChange={e => setUser(e.target.value)} />
          <label htmlFor="tok">API token</label><input id="tok" className={field} type="password" value={token} onChange={e => setToken(e.target.value)} placeholder="Empty in dev mode" />
        </div>
        <div className="flex gap-2 mt-3">
          <button className={btnPrimary} onClick={() => { saveConf({ server, user, token }); setMsg('Saved.'); onSaved() }}>Save</button>
          <button className={btn} onClick={onSeed} disabled={busy}>{busy ? 'Loading demo...' : 'Reset demo repository'}</button>
        </div>
        {msg && <p className="text-sm text-zinc-400 mt-2">{msg}</p>}
      </section>

      <section>
        <h2 className="text-sm font-semibold mb-1">Storage</h2>
        <p className="text-xs text-zinc-500 mb-3">
          Originals stay on your drives or NAS and are tracked by hash. Only timelines and proxies are stored here.
          Leave the bucket empty to keep everything in a folder on the server ({st.mode === 'bucket' ? 'currently using a bucket' : 'current setting'}).
        </p>
        <div className="grid grid-cols-[140px_1fr] gap-3 items-center text-sm">
          <label htmlFor="ep">Endpoint</label><input id="ep" className={field} value={st.endpoint} onChange={set('endpoint')} placeholder="https://<account>.r2.cloudflarestorage.com" />
          <label htmlFor="bk">Bucket</label><input id="bk" className={field} value={st.bucket} onChange={set('bucket')} />
          <label htmlFor="rg">Region</label><input id="rg" className={field} value={st.region} onChange={set('region')} />
          <label htmlFor="ak">Access key</label><input id="ak" className={field} value={st.key} onChange={set('key')} />
          <label htmlFor="sk">Secret key</label><input id="sk" className={field} type="password" value={st.secret} onChange={set('secret')} />
          <label htmlFor="pe">Public endpoint</label><input id="pe" className={field} value={st.public_endpoint} onChange={set('public_endpoint')} placeholder="Only if clients reach the bucket at a different URL" />
          <span>Managed storage</span>
          <label className="flex items-center gap-2 text-zinc-300"><input type="checkbox" checked={st.managed} onChange={set('managed')} /> Use Cutline managed storage (Cloudflare R2) when available</label>
        </div>
        <div className="flex gap-2 mt-3">
          <button className={btn} onClick={async () => setTest(await api('/settings/storage/test', { body: st }))}>Test connection</button>
          <button className={btnPrimary} onClick={async () => { await api('/settings/storage', { method: 'PUT', body: st }); setTest({ ok: true, message: 'Storage saved.' }) }}>Save storage</button>
        </div>
        {test && <p className={`text-sm mt-2 ${test.ok ? 'text-emerald-300' : 'text-red-300'}`}>{test.message}</p>}
      </section>
    </div>
  )
}
