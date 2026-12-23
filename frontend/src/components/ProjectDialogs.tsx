import { FileAudio2, FolderOpen, HardDrive, LoaderCircle, Save, Trash2 } from 'lucide-react'
import { Modal } from '@/components/Modal'
import type { ProjectLibrary } from '@/lib/useProjectLibrary'

type Props = { projects: ProjectLibrary; projectId: string; projectName: string; opening: boolean; recordingWarning: string }

/** Saving, the local project library, and replacing the workspace with a project. */
export function ProjectDialogs({ projects, projectId, projectName, opening, recordingWarning }: Props) {
  const { saveOpen, setSaveOpen, savingProject, saveClash, projectError, libraryOpen, setLibraryOpen, projectList, pendingOpen, setPendingOpen } = projects
  return <>
    <Modal open={saveOpen} title={projectId?'Save project changes':'Save a local project'} onClose={()=>{if(!savingProject)setSaveOpen(false)}}>
      <form onSubmit={e=>{e.preventDefault();void projects.commitSave()}}>
        <p className="dialog-copy">The audio file, transcript edits, and transcription settings will be saved in this browser on this Mac. Nothing is uploaded. Saving a project is always manual. Browser cleanup or clearing site data may remove saved projects. Export transcript files separately for a text or caption backup; transcript exports do not include audio or settings.</p>
        <label className="dialog-label" htmlFor="project-name">Project name</label>
        <input id="project-name" className="dialog-input" data-autofocus maxLength={100} value={projects.projectNameInput}
          onChange={e=>projects.setProjectNameInput(e.target.value)} placeholder="Give this project a name"/>
        {saveClash&&<div className="dialog-error" role="alert">This project was saved in another window after you opened it. Replacing it removes that version. Save a copy to keep both.</div>}
        {projectId&&!saveClash&&<p className="dialog-note">This replaces the saved version of “{projectName}” with the current workspace contents.</p>}
        {projectError&&<div className="dialog-error" role="alert">{projectError}</div>}
        <div className="dialog-actions">
          <button type="button" className="button-secondary" onClick={()=>setSaveOpen(false)} disabled={savingProject}>Cancel</button>
          {saveClash
            ?<>
              <button type="button" className="button-danger" onClick={()=>void projects.commitSave('replace')} disabled={savingProject}>Replace that version</button>
              <button type="button" className="button-primary" onClick={()=>void projects.commitSave('copy')} disabled={savingProject}>Save a copy</button>
            </>
            :<button type="submit" className="button-primary" disabled={savingProject}>
              <Save size={15}/>{savingProject?'Saving…':projectId?'Save changes':'Save project'}
            </button>}
        </div>
      </form>
    </Modal>
    <Modal open={libraryOpen} title="Local projects" onClose={()=>setLibraryOpen(false)} wide>
      <p className="dialog-copy">Projects are stored only in this browser for this local app address on this Mac. Browser cleanup or clearing site data may remove them. Opening restores audio, transcript edits, and settings; Export transcript files separately for a text or caption backup; transcript exports do not include audio or settings.</p>
      {projectError&&<div className="dialog-error" role="alert">{projectError}</div>}
      {projects.projectListLoading
        ?<div className="project-loading"><LoaderCircle size={18} className="spin"/> Reading local projects…</div>
        :!projectList.length
        ?<div className="project-library-empty">
          <div className="empty-orb"><FolderOpen size={22}/></div><h3>No saved projects yet</h3>
          <p>Choose <b>Save project</b> after selecting audio to keep a local copy you can reopen later.</p>
        </div>
        :<div className="project-list">{projectList.map(project=><article className="project-card" key={project.id}>
          <div className="project-card-icon"><FileAudio2 size={18}/></div>
          <div className="project-card-info">
            <strong>{project.name}</strong><span title={project.fileName}>{project.fileName}</span>
            <small>{new Date(project.savedAt).toLocaleString()} <i/> {project.segments.length} transcript segments</small>
          </div>
          <button className="button-secondary project-open" onClick={()=>projects.activateProject(project)} disabled={opening}><FolderOpen size={14}/> Open</button>
          <button className="icon-button delete-project" onClick={()=>projects.requestDeleteProject(project)}
            aria-label={`Delete saved project ${project.name}`} title="Delete project"><Trash2 size={16}/></button>
        </article>)}</div>}
      <div className="dialog-actions library-actions">
        <span className="storage-location"><HardDrive size={14}/> Browser storage on this Mac</span>
        <button type="button" className="button-secondary" onClick={()=>setLibraryOpen(false)}>Close</button>
      </div>
    </Modal>
    <Modal open={Boolean(pendingOpen)} title="Replace the current workspace?" onClose={()=>setPendingOpen(null)}>
      <p className="dialog-copy">There are unsaved changes in the current workspace. Opening “{pendingOpen?.name}” will replace them. Choose Keep working if you want to save the current work first.{recordingWarning}</p>
      <div className="dialog-actions">
        <button className="button-secondary" onClick={()=>setPendingOpen(null)}>Keep working</button>
        <button className="button-danger" onClick={()=>pendingOpen&&void projects.restoreProject(pendingOpen)}>Discard and open</button>
      </div>
    </Modal>
  </>
}

export function DeleteProjectDialog({ projects }: { projects: ProjectLibrary }) {
  const { deleteTarget, setDeleteTarget } = projects
  return <Modal open={Boolean(deleteTarget)} title="Delete saved project?" onClose={()=>setDeleteTarget(null)}>
    <p className="dialog-copy">“{deleteTarget?.name}” and its saved audio, transcript, and settings will be removed from this browser. This cannot be undone. If this project is open, the current workspace copy will stay open.</p>
    <div className="dialog-actions">
      <button className="button-secondary" onClick={()=>setDeleteTarget(null)}>Cancel</button>
      <button className="button-danger" onClick={()=>void projects.confirmDeleteProject()}><Trash2 size={14}/> Delete project</button>
    </div>
  </Modal>
}
