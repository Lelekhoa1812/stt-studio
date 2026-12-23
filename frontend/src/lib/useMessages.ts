import { useEffect, useRef, useState } from 'react'

/** The page's error and success messages. */
export function useMessages() {
  const [error, setError] = useState(''), [notice, setNotice] = useState('')
  const noticeTimer = useRef<number | undefined>(undefined)
  useEffect(() => { if (error) setNotice('') }, [error])  // an old success message beside a new error reads as if both were true
  const flash = (message: string, ms = 4000) => {
    window.clearTimeout(noticeTimer.current); setNotice(message); noticeTimer.current = window.setTimeout(() => setNotice(''), ms)
  }
  return { error, setError, notice, setNotice, flash }
}
