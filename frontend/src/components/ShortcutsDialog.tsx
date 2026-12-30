import { Modal } from '@/components/Modal'

const GROUPS: Array<[string, Array<[string[], string]>]> = [
  ['Playback and lines', [
    [['Space'], 'Play or pause'],
    [['J', '←'], 'Go back 5 seconds'],
    [['L', '→'], 'Go forward 5 seconds'],
    [['Alt', '↑', '↓'], 'Move to the line above or below'],
  ]],
  ['Find and edit', [
    [['⌘/Ctrl + F'], 'Search the transcript'],
    [['Esc'], 'Clear the search, or close a dialog'],
    [['⌘/Ctrl + Z'], 'Undo an edit'],
    [['⇧ ⌘/Ctrl + Z', 'Ctrl + Y'], 'Redo an edit'],
  ]],
  ['Workspace', [
    [['⌘/Ctrl + Enter'], 'Start a transcription'],
    [['?'], 'Show this list'],
  ]],
]

export function ShortcutsDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  return <Modal open={open} title="Keyboard shortcuts" onClose={onClose}>
    {open && GROUPS.map(([title, rows]) => <section key={title} className="shortcut-group">
      <h3>{title}</h3>
      <dl>{rows.map(([keys, action]) => <div key={action}><dt>{keys.map(key => <kbd key={key}>{key}</kbd>)}</dt><dd>{action}</dd></div>)}</dl>
    </section>)}
    <p className="field-hint">Single keys work when you are not typing in a field. Playback keys need audio.</p>
  </Modal>
}
