import { Download, FolderOpen, Save, Upload } from 'lucide-react'
import type { Documents } from '@/lib/useDocuments'
import type { ProjectLibrary } from '@/lib/useProjectLibrary'

type Props = { docs: Documents; projects: ProjectLibrary; workspaceFilename?: string; hasFile: boolean; locked: boolean; onImport: () => void }

export function Topbar({ docs, projects, workspaceFilename, hasFile, locked, onImport }: Props) {
  const { historyOpen, viewed, projectId, projectName, projectDirty } = docs
  const disabled = locked || projects.savingProject
  const title = historyOpen
    ? (viewed ? viewed.filename || 'Untitled audio' : 'Saved transcripts')
    : <>{projectName || workspaceFilename || 'New transcription'}{projectDirty&&projectId&&<i className="dirty-mark" title="Unsaved project changes"> •</i>}</>
  const saveLabel = projectId?'Save changes':'Save project'
  return <header className="topbar"><div className="breadcrumb"><span className="crumb-root">{historyOpen ? 'History' : 'Workspace'} <span>/</span> </span><strong>{title}</strong></div>
    {!historyOpen&&<div className="top-actions">
      <button className="top-action" onClick={projects.openLibrary} disabled={disabled} aria-label="Open project" title="Open project">
        <FolderOpen size={15}/><span>Open project</span>
      </button>
      <button className="top-action" onClick={onImport} disabled={disabled} aria-label="Import project file" title="Import project file">
        <Upload size={15}/><span>Import file</span>
      </button>
      <button className="top-action" onClick={projects.exportProjectFile} disabled={!hasFile||disabled} aria-label="Download project file" title="Download project file">
        <Download size={15}/><span>Download file</span>
      </button>
      <button className="top-action save-action" onClick={projects.beginSave} disabled={!hasFile||disabled} aria-label={saveLabel} title={saveLabel}>
        <Save size={15}/><span>{saveLabel}</span>
      </button>
    </div>}
  </header>
}
