import { useEffect, useRef } from 'react'
import type { useActiveSegment } from '@/lib/useActiveSegment'
import type { Documents } from '@/lib/useDocuments'
import type { usePlayer } from '@/lib/usePlayer'
import type { RunControl } from '@/lib/useRunControl'
import type { TranscriptSearch } from '@/lib/useTranscriptSearch'

type Context = {
  docs: Documents; search: TranscriptSearch; selection: ReturnType<typeof useActiveSegment>; player: ReturnType<typeof usePlayer>; control: RunControl
  onHelp: () => void
  /** Set while the app is hidden, so keys cannot act on what nobody can see. */
  disabled: boolean
}

/** The app's keyboard shortcuts. */
export function useShortcuts({ docs, search, selection, player, control, onHelp, disabled }: Context) {
  const { panelSegments, transcript, historyOpen } = docs
  const { query, setQuery, searchRef, filtered } = search
  const { activeSegmentId, setActiveSegmentId } = selection
  // Moves the keyboard-active segment and seeks the audio to its start. With no active segment, the first press picks the one at the playhead.
  const moveActiveSegment = (step: 1 | -1) => {
    if (!filtered.length) return
    const current = filtered.findIndex(s => s.id === activeSegmentId)
    let base = 0
    filtered.forEach((s, i) => { if (s.start <= player.currentTime) base = i })
    const next = current < 0 ? base : Math.min(filtered.length - 1, Math.max(0, current + step))
    setActiveSegmentId(filtered[next].id); player.seek(filtered[next].start)
  }
  const handleKey = (e: globalThis.KeyboardEvent) => {
    if (disabled) return
    const target = e.target as HTMLElement
    const command = e.metaKey || e.ctrlKey
    // Cmd/Ctrl+F jumps to the transcript search from anywhere in the app, except dialogs.
    if (command && !e.altKey && e.key.toLowerCase() === 'f' && !target.closest('dialog[open]') && searchRef.current) {
      e.preventDefault(); searchRef.current.focus(); searchRef.current.select(); return
    }
    if (e.defaultPrevented||target.closest('dialog[open]')||target.matches('input,textarea,select,[contenteditable="true"]')||target.isContentEditable)return
    if (e.key === 'Escape' && query) setQuery('')
    if (e.key === '?' && !command && !e.altKey) { e.preventDefault(); onHelp(); return }
    const step = e.key === 'ArrowLeft' || e.key.toLowerCase() === 'j' ? -5 : e.key === 'ArrowRight' || e.key.toLowerCase() === 'l' ? 5 : 0
    const audio = player.ref.current
    if (step && player.src && audio && !command && !e.altKey && !e.shiftKey) {
      e.preventDefault(); player.seek(Math.min(Math.max(0, audio.currentTime + step), Number.isFinite(audio.duration) ? audio.duration : Infinity)); return
    }
    if (command && !e.altKey && e.key.toLowerCase() === 'z' && panelSegments.length) {
      e.preventDefault(); if (e.shiftKey) transcript.redo(); else transcript.undo(); return
    }
    // Space keeps its native behaviour on buttons and links, so keyboard users can still activate them.
    if (e.key === ' ' && player.src && !target.closest('button,a,summary,[role="button"],[role="switch"],[role="checkbox"]')) {
      e.preventDefault(); player.toggle(); return
    }
    if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && e.altKey && !command && filtered.length) { // plain arrows scroll
      e.preventDefault(); moveActiveSegment(e.key === 'ArrowDown' ? 1 : -1); return
    }
    if (e.key==='Enter' && command && !historyOpen && control.canRunByKey) { e.preventDefault(); control.runByKey() }
  }
  // Shortcuts listen on the window, so they also work when focus is on the page body (for example after clicking a heading).
  const keyHandler = useRef(handleKey)
  useEffect(() => { keyHandler.current = handleKey })
  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => keyHandler.current(e)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
}
