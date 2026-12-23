import { Check, X } from 'lucide-react'

type Props = { error: string; notice: string; status: string; onDismiss: () => void }

/** The error and success alerts, and the run status read to screen readers. */
export function Messages({ error, notice, status, onDismiss }: Props) {
  return <>
    {error&&<div className="alert error-alert" role="alert">
      <div><strong>Something needs attention</strong><span>{error}</span></div>
      <button className="icon-button" onClick={onDismiss} aria-label="Dismiss error"><X size={16}/></button>
    </div>}
    <div className="sr-only" role="status">{status}</div>
    {notice&&<div className="alert success-alert" role="status"><Check size={16}/>{notice}</div>}
  </>
}
