// Saved projects live in this browser's IndexedDB: the audio, the transcript and the run settings.
import type { Segment } from './transcript'

export type ProjectSettings = { model: string; compute: string; language: string; beam: number; vad: boolean; prompt: string }
export type Project = { id: string; schemaVersion: 1; name: string; audio: Blob; fileName: string; mimeType: string; settings: ProjectSettings; segments: Segment[]; createdAt: number; savedAt: number; duration?: number; speakerNames?: Record<string, string> }
const PROJECT_DB = 'stt-studio-local-projects'
const PROJECT_STORE = 'projects'
function openProjectDB(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(PROJECT_DB, 1)
    request.onupgradeneeded = () => request.result.createObjectStore(PROJECT_STORE, { keyPath: 'id' })
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error || new Error('Could not open local project storage.'))
  })
}
export async function readProjects(): Promise<Project[]> {
  const db = await openProjectDB()
  return new Promise((resolve, reject) => { const tx = db.transaction(PROJECT_STORE, 'readonly'), request = tx.objectStore(PROJECT_STORE).getAll(); request.onsuccess = () => resolve((request.result as Project[]).sort((a,b)=>b.savedAt-a.savedAt)); request.onerror = () => reject(request.error || new Error('Could not read saved projects.')); tx.oncomplete = () => db.close(); tx.onerror = () => { db.close(); reject(tx.error) } })
}
export async function writeProject(project: Project): Promise<void> {
  const db = await openProjectDB()
  return new Promise((resolve, reject) => { const tx = db.transaction(PROJECT_STORE, 'readwrite'); tx.objectStore(PROJECT_STORE).put(project); tx.oncomplete = () => { db.close(); resolve() }; tx.onerror = () => { db.close(); reject(tx.error || new Error('Could not save this project.')) }; tx.onabort = () => { db.close(); reject(tx.error || new Error('Could not save this project.')) } })
}
export async function removeProject(id: string): Promise<void> {
  const db = await openProjectDB()
  return new Promise((resolve, reject) => { const tx = db.transaction(PROJECT_STORE, 'readwrite'); tx.objectStore(PROJECT_STORE).delete(id); tx.oncomplete = () => { db.close(); resolve() }; tx.onerror = () => { db.close(); reject(tx.error || new Error('Could not delete this project.')) } })
}
