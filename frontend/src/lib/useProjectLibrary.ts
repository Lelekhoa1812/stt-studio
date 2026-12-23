import { useEffect, useRef, useState } from 'react'
import { saveBlob } from '@/lib/api'
import { prettyError } from '@/lib/jobs'
import { REPOSITORY_ID } from '@/lib/models'
import { ProjectFileError, decodeProjectFile, encodeProjectFile, projectFileName } from '@/lib/projectFile'
import { readProjects, removeProject, writeProject, type Project } from '@/lib/projects'
import { abandonedDrafts, projectKey, type Draft } from '@/lib/session'
import { normalizeSegments, sameTranscript } from '@/lib/transcript'
import type { Documents } from '@/lib/useDocuments'
import type { Engine } from '@/lib/useEngine'
import type { useMessages } from '@/lib/useMessages'
import type { RunOptions } from '@/lib/useRunSettings'
import type { RunState } from '@/lib/useRunState'
import type { SourceFile } from '@/lib/useSourceFile'
import { cleanSpeakerNames } from '@/lib/useSpeakerNames'

type Context = {
  docs: Documents; messages: ReturnType<typeof useMessages>; run: RunState; source: SourceFile; options: RunOptions; engine: Engine; duration: number
}

/** Projects saved in this browser, and project files: save, open, import, export and delete. */
export function useProjectLibrary({ docs, messages: { setError, flash }, run, source, options, engine, duration }: Context) {
  const { running, workspace, workspaceNames, segments, speakerNames, projectId, setProjectId, projectName, setProjectName, setProjectDirty,
    setDraftOnlyJob, openedSavedAt, drafts, forgetDraft } = docs
  const { busy, setBusy, modelLoading, setPollingPaused, isProcessing } = run
  const { file, setFile, setAudioUrl, setUnsavedRecording, emptyWorkspace, workspaceAtRisk } = source
  const { settings, setSettings, translate, setTranslate, labelSpeakers, setLabelSpeakers } = options
  const [projectList, setProjectList] = useState<Project[]>([])
  const [saveOpen, setSaveOpen] = useState(false), [libraryOpen, setLibraryOpen] = useState(false), [projectListLoading, setProjectListLoading] = useState(false)
  const [projectNameInput, setProjectNameInput] = useState(''), [pendingOpen, setPendingOpen] = useState<Project | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<Project | null>(null), [projectError, setProjectError] = useState('')
  const [saveClash, setSaveClash] = useState(false), [savingProject, setSavingProject] = useState(false)
  const savingRef = useRef(false)
  // Edits made in the workspace also change the open project's saved copy, so mark it.
  useEffect(() => { if (workspace.canUndo) setProjectDirty(true) }, [segments])

  const refreshProjects = async () => {
    setProjectListLoading(true); setProjectError('')
    try { setProjectList(await readProjects()) } catch (e) { setProjectError(prettyError(e)) } finally { setProjectListLoading(false) }
  }
  const projectSettings = { ...settings, translate, labelSpeakers }
  const beginSave = () => {
    if (!file) { setError('Choose an audio file before saving a project.'); return }
    if (running || busy || modelLoading) { setError('Wait for the current operation to finish before saving this project.'); return }
    setError(''); setProjectError(''); setProjectNameInput(projectName || file.name.replace(/\.[^.]+$/, '')); setSaveClash(false); setSaveOpen(true)
  }
  const commitSave = async (choice?: 'replace' | 'copy') => {
    if (!file) return
    const name = projectNameInput.trim()
    if (!name) { setProjectError('Enter a name for this project.'); return }
    if (savingRef.current) return
    savingRef.current = true; setSavingProject(true)
    try {
      const previous = projectId ? (await readProjects()).find(p=>p.id===projectId) : undefined
      if (!choice && previous && openedSavedAt.current !== undefined && previous.savedAt !== openedSavedAt.current) { setSaveClash(true); return }
      const target = choice === 'copy' ? '' : projectId
      const project: Project = {
        id: target || (crypto.randomUUID?.() ?? `project-${Date.now()}-${Math.random().toString(36).slice(2)}`), schemaVersion: 1,
        name: choice === 'copy' ? `${name.slice(0, 90)} (copy)` : name, audio: file.slice(0,file.size,file.type || 'application/octet-stream'),
        fileName: file.name, mimeType: file.type || 'application/octet-stream', settings: projectSettings,
        segments: segments.map(({id,start,end,text,speaker,unsure})=>({id,start,end,text,...(speaker?{speaker}:{}),...(unsure?{unsure}:{})})), speakerNames: cleanSpeakerNames(speakerNames),
        createdAt: previous?.createdAt ?? Date.now(), savedAt: Date.now(), duration: duration || undefined,
      }
      await writeProject(project); workspace.savedAsProject(project.id, project.savedAt); setUnsavedRecording(null); openedSavedAt.current = project.savedAt
      setSaveClash(false); setProjectId(project.id); setProjectName(project.name); setProjectDirty(false); setSaveOpen(false)
      flash('Project saved in this browser on this Mac.'); await refreshProjects()
    } catch (e) {
      const message = e instanceof DOMException && e.name === 'QuotaExceededError'
        ? 'Browser storage is full. Delete an older project or free space, then try again.' : prettyError(e)
      setProjectError(message)
    } finally { savingRef.current = false; setSavingProject(false) }
  }
  const openLibrary = async () => {
    if (isProcessing) { setError('Wait for the current operation to finish before opening a project.'); return }
    setLibraryOpen(true); setError(''); await refreshProjects()
  }
  const restoreProject = async (project: Project, chosen?: Draft) => {
    try {
      const ofProject = (item: Draft) => Boolean(project.id) && item.jobId === projectKey(project.id)
      const recovered = chosen ?? drafts.find(ofProject) ?? (await abandonedDrafts()).find(ofProject)
      const savedRows = normalizeSegments(project.segments)
      // Recovered edits belong to the save they were made on, so a newer save by another window is still noticed.
      const madeOn = recovered ? recovered.editedAt ?? (sameTranscript(recovered.baseline, savedRows) ? project.savedAt : 0) : project.savedAt
      if (project.schemaVersion !== 1 || !(project.audio instanceof Blob) || !project.settings || !Array.isArray(project.segments)) {
        throw new Error('This saved project uses an unsupported or incomplete format.')
      }
      const restoredFile = new File([project.audio], project.fileName, {type:project.mimeType})
      emptyWorkspace(); setAudioUrl(URL.createObjectURL(project.audio)); setFile(restoredFile); setUnsavedRecording(null)
      workspace.load(savedRows, { projectId: project.id || `import-${Date.now()}`, editedAt: madeOn, names: project.speakerNames, from: recovered })
      workspaceNames.load(recovered?.names ?? project.speakerNames); setBusy(false); setPollingPaused(false); setDraftOnlyJob(false)
      if (!engine.models.some(item=>item.id===project.settings.model) && REPOSITORY_ID.test(project.settings.model)) engine.rememberCustomModel(project.settings.model)
      const { translate: savedTranslate, labelSpeakers: savedLabels, ...runSettings } = project.settings
      setSettings(runSettings); setTranslate(savedTranslate ?? false); setLabelSpeakers(savedLabels ?? false)
      openedSavedAt.current = project.id ? madeOn : undefined
      setProjectId(project.id); setProjectName(project.name); setProjectDirty(Boolean(recovered)); setPendingOpen(null); setLibraryOpen(false); setError('')
      if (recovered) forgetDraft(recovered)
      flash(recovered ? `Opened “${project.name}” with the unsaved edits from your last visit. Save changes to keep them.`
        : project.id ? `Opened “${project.name}” from local browser storage.`
        : `Imported “${project.name}” from a project file. Save it to keep a copy in this browser.`)
    } catch (e) { setError(prettyError(e)); setPendingOpen(null) }
  }
  const activateProject = (project: Project) => {
    if (isProcessing) { setError('Wait for the current operation to finish before opening a project.'); return }
    setLibraryOpen(false); if (workspaceAtRisk()) setPendingOpen(project); else void restoreProject(project)
  }
  const exportProjectFile = () => {
    if (!file) { setError('Choose an audio file before exporting a project.'); return }
    if (running || busy || modelLoading) { setError('Wait for the current operation to finish before exporting this project.'); return }
    try {
      const name = projectName.trim() || file.name.replace(/\.[^.]+$/, '')
      const saved = projectId ? projectList.find(p=>p.id===projectId) : undefined
      const blob = encodeProjectFile({ name, createdAt: saved?.createdAt ?? Date.now(), savedAt: Date.now(), duration: duration || undefined,
        settings: projectSettings, segments: segments.map(({start,end,text,speaker,unsure})=>({start,end,text,...(speaker?{speaker}:{}),...(unsure?{unsure}:{})})),
        speakerNames: cleanSpeakerNames(speakerNames), audio: file, fileName: file.name, mimeType: file.type || 'application/octet-stream' })
      saveBlob(blob, projectFileName(name)); setUnsavedRecording(null)
      flash(`Exported “${name}” as a project file.`)
    } catch (e) { setError(e instanceof ProjectFileError ? e.message : prettyError(e)) }
  }
  const importProjectFile = async (picked: File) => {
    if (isProcessing) { setError('Wait for the current operation to finish before importing a project.'); return }
    setError(''); setProjectError('')
    try {
      const { manifest, audio } = await decodeProjectFile(picked)
      // An empty id marks an imported copy that is not in browser storage until the user saves it.
      const project: Project = { id: '', schemaVersion: 1, name: manifest.name, audio, fileName: manifest.audio.fileName, mimeType: manifest.audio.mimeType,
        settings: manifest.settings, segments: manifest.segments.map((s,i)=>({id:String(i), ...s})), speakerNames: manifest.speakerNames ?? {},
        createdAt: manifest.createdAt, savedAt: manifest.savedAt, duration: manifest.duration }
      if (workspaceAtRisk()) setPendingOpen(project); else await restoreProject(project)
    } catch (e) { setError(e instanceof ProjectFileError ? e.message : prettyError(e)) }
  }
  const requestDeleteProject = (project: Project) => { setProjectError(''); setDeleteTarget(project) }
  const confirmDeleteProject = async () => {
    if (!deleteTarget) return
    try {
      await removeProject(deleteTarget.id)
      if (projectId===deleteTarget.id) { setProjectId(''); setProjectName(''); setProjectDirty(Boolean(file)) }
      setDeleteTarget(null); await refreshProjects(); flash('Saved project deleted from this browser.')
    } catch (e) { setProjectError(prettyError(e)); setDeleteTarget(null) }
  }

  return {
    projectList, saveOpen, setSaveOpen, libraryOpen, setLibraryOpen, projectListLoading, projectNameInput, setProjectNameInput, pendingOpen, setPendingOpen,
    deleteTarget, setDeleteTarget, projectError, saveClash, savingProject, beginSave, commitSave, openLibrary, activateProject, restoreProject,
    exportProjectFile, importProjectFile, requestDeleteProject, confirmDeleteProject,
  }
}
export type ProjectLibrary = ReturnType<typeof useProjectLibrary>
