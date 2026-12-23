import { api } from '@/lib/api'

export type FolderCount = { folder: string; count: number }

export const listFolders = async () => (await api<{ folders: FolderCount[] }>('/api/folders')).folders ?? []
/** In the folder or in one under it. */
export const inFolder = (folder: string | null | undefined, parent: string) => Boolean(folder) && (folder === parent || folder!.startsWith(`${parent}/`))
export const FOLDER_HELP = 'Use / for a folder inside a folder, for example Clients/Acme.'
