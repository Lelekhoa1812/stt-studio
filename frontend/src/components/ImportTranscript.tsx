import { useRef, useState, type ChangeEvent } from 'react'
import { FileUp, LoaderCircle } from 'lucide-react'
import { api } from '@/lib/api'
import { readableError } from '@/lib/errors'

const MAX_BYTES = 2 * 1024 * 1024  // the engine's own limit

type Props = { folder: string; onImported: (jobs: Array<Record<string, unknown>>) => void; onError: (message: string) => void }

/** Brings subtitle and text files into History. Each becomes a saved transcript without audio. */
export function ImportTranscript({ folder, onImported, onError }: Props) {
  const picker = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const choose = async (event: ChangeEvent<HTMLInputElement>) => {
    const files = [...(event.target.files ?? [])]
    event.target.value = ''
    if (!files.length) return
    setBusy(true); onError('')
    const done: Array<Record<string, unknown>> = [], failed: string[] = []
    for (const file of files) {
      try {
        if (file.size > MAX_BYTES) throw new Error('The file is larger than 2 MB.')
        const body = new FormData()
        body.append('file', file)
        if (folder) body.append('folder', folder)
        done.push(await api<Record<string, unknown>>('/api/import', { method: 'POST', body }))
      } catch (e) { failed.push(`${file.name}: ${readableError(e)}`) }
    }
    setBusy(false); onError(failed.join(' ')); onImported(done)
  }
  return <>
    <button type="button" className="button-secondary icon-only" aria-disabled={busy} onClick={() => { if (!busy) picker.current?.click() }}
      aria-label={busy ? 'Importing transcript' : 'Import transcript'} title="Import a .srt, .vtt or .txt file as a saved transcript">
      {busy ? <LoaderCircle size={14} className="spin"/> : <FileUp size={14}/>}
    </button>
    <input ref={picker} type="file" accept=".srt,.vtt,.txt" multiple hidden aria-label="Transcript files to import" onChange={e => void choose(e)}/>
  </>
}
