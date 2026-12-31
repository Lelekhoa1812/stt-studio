import { createContext, useContext, useEffect, useId, useRef, type KeyboardEvent } from 'react'
import { X } from 'lucide-react'

const FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]):not([type=hidden]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])'

// A closed dialog gives focus back to the button that opened it. When the dialog deleted that button's row, now or once the
// list reloads, focus goes to the heading of the same panel, so a keyboard user does not start again from the top of the page.
function keepFocusNear(opener: HTMLElement, home: Element | null) {
  const settle = () => {
    const active = document.activeElement
    if (active && active !== document.body && active !== opener && !active.closest('dialog:not([open])')) return stop()  // the person has moved on
    if (opener.isConnected && !opener.matches(':disabled')) return
    stop()
    const heading = (home?.isConnected ? home : document).querySelector<HTMLElement>('h1, h2')
    if (heading) { heading.tabIndex = -1; heading.focus({ preventScroll: true }) }
  }
  const observer = new MutationObserver(settle)
  const timer = window.setTimeout(() => stop(), 5000)
  const stop = () => { observer.disconnect(); window.clearTimeout(timer) }
  observer.observe(document.body, { childList: true, subtree: true, attributeFilter: ['disabled'] })
  settle()
}

// True while the app is hidden behind the token prompt. A dialog shown then would be invisible and still block the prompt,
// so every dialog stays closed until the app is back.
export const DialogsHeld = createContext(false)

export function Modal({open,title,onClose,children,wide=false}:{open:boolean;title:string;onClose:()=>void;children:React.ReactNode;wide?:boolean}) {
  const ref = useRef<HTMLDialogElement>(null)
  const opener = useRef<{ button: HTMLElement; home: Element | null } | null>(null)
  // Each instance gets its own ids, so two dialogs with the same title never collide.
  const id = useId()
  const titleId = `${id}-title`
  const bodyId = `${id}-body`
  const show = !useContext(DialogsHeld) && open
  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (show && !dialog.open) {
      const button = document.activeElement
      opener.current = button instanceof HTMLElement && button !== document.body ? { button, home: button.closest('section, dialog') } : null
      dialog.showModal()
      requestAnimationFrame(() => dialog.querySelector<HTMLElement>('[data-autofocus]')?.focus())
    } else if (!show && dialog.open) {
      dialog.close()
      if (opener.current) keepFocusNear(opener.current.button, opener.current.home)
      opener.current = null
    }
  }, [show])
  // Native dialogs do not keep Tab inside themselves, so cycle focus between the first and last control.
  const trapTab = (e: KeyboardEvent<HTMLDialogElement>) => {
    const dialog = ref.current
    if (e.key !== 'Tab' || !dialog) return
    const items = Array.from(dialog.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(el => el.getClientRects().length > 0)
    if (!items.length) return
    const first = items[0]
    const last = items[items.length - 1]
    const active = document.activeElement
    const outside = !active || !dialog.contains(active)
    if (e.shiftKey && (outside || active === first)) { e.preventDefault(); last.focus() }
    else if (!e.shiftKey && (outside || active === last)) { e.preventDefault(); first.focus() }
  }
  return <dialog ref={ref} className={wide ? 'app-dialog wide-dialog' : 'app-dialog'} aria-labelledby={titleId} aria-describedby={bodyId} onKeyDown={trapTab} onCancel={e=>{e.preventDefault();onClose()}} onClick={e=>{if(e.target===ref.current)onClose()}}><div className="dialog-heading"><h2 id={titleId}>{title}</h2><button className="icon-button" onClick={onClose} aria-label="Close dialog"><X size={17}/></button></div><div className="dialog-body" id={bodyId}>{children}</div></dialog>
}
