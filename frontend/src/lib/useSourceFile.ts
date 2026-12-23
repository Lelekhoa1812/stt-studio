import { type DragEvent, useEffect, useRef, useState } from 'react'
import { isAcceptedMediaFile, type MediaCaps } from '@/lib/mediaAccept'
import type { Documents } from '@/lib/useDocuments'
import type { useMessages } from '@/lib/useMessages'

type Context = { docs: Documents; messages: ReturnType<typeof useMessages>; isProcessing: boolean; mediaCaps: MediaCaps | null }

/** The audio in the workspace: choosing, recording, replacing and removing it. */
export function useSourceFile({ docs, messages: { setError, flash }, isProcessing, mediaCaps }: Context) {
  const { setJob, workspace, workspaceNames, setProjectId, setProjectName, projectDirty, setProjectDirty, setDraftOnlyJob, openedSavedAt } = docs
  const inputRef = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null), [dragging, setDragging] = useState(false), [recording, setRecording] = useState(false)
  const [audioUrl, setAudioUrl] = useState('')
  const [heldRecording, setHeldRecording] = useState<File | null>(null)
  // The recording now in the workspace, until it is transcribed or saved. Like a held one, it exists nowhere else.
  const [unsavedRecording, setUnsavedRecording] = useState<File | null>(null)
  const recordings = useRef(new WeakSet<File>())
  const [awaitingAudio, setAwaitingAudio] = useState(false)
  const [pendingFile, setPendingFile] = useState<File | null>(null), [removeConfirm, setRemoveConfirm] = useState(false)
  const locked = isProcessing || recording

  // A file dropped outside the dropzone must not make the browser open it and replace the workspace. Only the dropzone accepts files.
  useEffect(() => {
    const keepPageInPlace = (e: Event) => e.preventDefault()
    window.addEventListener('dragover', keepPageInPlace); window.addEventListener('drop', keepPageInPlace)
    return () => { window.removeEventListener('dragover', keepPageInPlace); window.removeEventListener('drop', keepPageInPlace) }
  }, [])
  useEffect(() => { if (audioUrl) return () => URL.revokeObjectURL(audioUrl) }, [audioUrl])

  const workspaceAtRisk = () => Boolean(unsavedRecording || (projectDirty && file) || workspace.pendingEdits()?.local)
  const emptyWorkspace = () => {
    setError(''); setJob(null); workspace.load([]); workspaceNames.load(); setProjectId(''); setProjectName('')
    setDraftOnlyJob(false); setAwaitingAudio(false); openedSavedAt.current = undefined
  }
  const applyFile = (f: File) => {
    emptyWorkspace(); setUnsavedRecording(recordings.current.has(f) ? f : null); setFile(f); setProjectDirty(true)
    setAudioUrl(URL.createObjectURL(f)); setPendingFile(null); setHeldRecording(held => held === f ? null : held)
  }
  // Recovered text without its audio keeps its place when the person picks the file it came from.
  const addAudio = (f: File) => { setFile(f); setAudioUrl(URL.createObjectURL(f)); setProjectDirty(true); setAwaitingAudio(false); flash('Audio added to the recovered transcript.') }
  const selectFile = (f?: File) => {
    if (!f || isProcessing) return
    if (!isAcceptedMediaFile(f, mediaCaps)) {
      setError(f.size === 0 ? 'This file is empty. Choose a recording that contains audio.' : 'Choose an audio or video file such as WAV, MP3, M4A, FLAC, OGG, or MOV.')
      return
    }
    if (awaitingAudio && !recordings.current.has(f)) { addAudio(f); return }
    if (workspaceAtRisk()) { setPendingFile(f); return }
    applyFile(f)
  }
  // A recording exists nowhere else, so it is kept until it is used or discarded, and the page asks before closing.
  const addRecording = (recorded: File) => { recordings.current.add(recorded); setHeldRecording(recorded); selectFile(recorded) }
  useEffect(() => {
    if (!heldRecording && !unsavedRecording) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [heldRecording, unsavedRecording])
  const clearWorkspace = () => { emptyWorkspace(); setFile(null); setProjectDirty(false); setAudioUrl(''); setUnsavedRecording(null) }
  const removeCurrentFile = () => { clearWorkspace(); setRemoveConfirm(false) }
  const requestRemoveFile = () => { if (projectDirty && file) setRemoveConfirm(true); else removeCurrentFile() }
  const onDrop = (e: DragEvent) => { e.preventDefault(); setDragging(false); if (!locked) selectFile(e.dataTransfer.files[0]) }

  return {
    inputRef, file, setFile, dragging, setDragging, setRecording, audioUrl, setAudioUrl, heldRecording, setHeldRecording, unsavedRecording,
    setUnsavedRecording, setAwaitingAudio, pendingFile, setPendingFile, removeConfirm, setRemoveConfirm, locked, workspaceAtRisk, emptyWorkspace,
    applyFile, selectFile, addRecording, clearWorkspace, removeCurrentFile, requestRemoveFile, onDrop,
  }
}
export type SourceFile = ReturnType<typeof useSourceFile>
