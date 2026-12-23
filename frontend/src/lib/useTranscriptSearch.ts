import { useMemo, useRef, useState } from 'react'
import type { Segment } from '@/lib/transcript'

/** The transcript search box and the lines it lists. `version` changes when the text is replaced, as by a restore. */
export function useTranscriptSearch(rows: Segment[], historyOpen: boolean, jobId: string | undefined, version: number) {
  const [query, setQuery] = useState('')
  const searchRef = useRef<HTMLInputElement>(null)
  // A line found by the search stays listed while it is corrected, even once it no longer matches.
  const found = useRef({ search: '', ids: new Set<string>() })
  const filtered = useMemo(() => {
    const term = query.trim() ? query.toLowerCase() : '', search = `${historyOpen}:${jobId}:${version}:${term}`
    if (found.current.search !== search) found.current = { search, ids: new Set() }
    if (!term) return rows
    const { ids } = found.current
    rows.forEach(s => { if (s.text.toLowerCase().includes(term)) ids.add(s.id) })
    return rows.filter(s => ids.has(s.id))
  }, [rows, query, historyOpen, jobId, version])
  return { query, setQuery, searchRef, filtered }
}
export type TranscriptSearch = ReturnType<typeof useTranscriptSearch>
