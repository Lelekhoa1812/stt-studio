import { useRef, useState, type FormEvent } from 'react'
import { Plus, X } from 'lucide-react'
import { api, sendJson } from '@/lib/api'
import { readableError } from '@/lib/errors'

const MAX_TAGS = 20, MAX_LENGTH = 40

/** The labels on one saved transcript. Each change replaces the whole set on the engine. */
export function TagEditor({ jobId, tags, onSaved }: { jobId: string; tags: string[]; onSaved: (tags: string[]) => void }) {
  const [draft, setDraft] = useState(''), [error, setError] = useState(''), [saving, setSaving] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const save = async (next: string[], after?: () => void) => {
    if (saving) return
    setSaving(true); setError('')
    try {
      const reply = await api<{ tags: string[] }>(`/api/jobs/${encodeURIComponent(jobId)}/tags`, sendJson('PUT', { tags: next }))
      onSaved(reply.tags); after?.()
    } catch (e) { setError(readableError(e)) } finally { setSaving(false) }
  }
  const add = (event: FormEvent) => {
    event.preventDefault()
    const tag = draft.trim()
    if (!tag) return
    if (tags.length >= MAX_TAGS) { setError(`A transcript can have at most ${MAX_TAGS} tags.`); return }
    void save([...tags, tag], () => setDraft(''))
  }
  return <div className="tag-editor" role="group" aria-label="Tags">
    {tags.length > 0 && <ul className="tag-list" aria-label="Tags on this transcript">
      {tags.map(tag => <li key={tag} className="tag-chip"><bdi>{tag}</bdi>
        <button type="button" aria-label={`Remove tag ${tag}`} title="Remove tag" aria-disabled={saving} onClick={() => void save(tags.filter(item => item !== tag), () => input.current?.focus())}><X size={13}/></button></li>)}
    </ul>}
    <form onSubmit={add}>
      <input ref={input} aria-label="Add a tag" placeholder="Add a tag…" value={draft} maxLength={MAX_LENGTH} onChange={e => setDraft(e.target.value)}/>
      <button type="submit" className="button-secondary icon-only" disabled={!draft.trim()} aria-disabled={saving} aria-label="Add tag" title="Add tag"><Plus size={15}/></button>
    </form>
    {error && <p className="subtle-error" role="alert">{error}</p>}
  </div>
}
