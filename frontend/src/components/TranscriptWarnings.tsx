/** The engine's doubts about a finished transcript, stored with the job so they survive a reload. */
export function TranscriptWarnings({ info }: { info: unknown }) {
  const raw = (info as { warnings?: unknown } | null | undefined)?.warnings
  const messages = Array.isArray(raw) ? raw.flatMap((item: { message?: unknown } | null) => typeof item?.message === 'string' ? [item.message] : []) : []
  if (!messages.length) return null
  return <div className="speaker-failure transcript-warnings" role="note">
    <strong>Check this transcript.</strong>{messages.map(message => <span key={message}>{message}</span>)}
  </div>
}
