import { useEffect, useState } from 'react'

/** The segment moved to with the arrow keys, kept in view. */
export function useActiveSegment() {
  const [activeSegmentId, setActiveSegmentId] = useState<string | null>(null)
  useEffect(() => {
    if (activeSegmentId) document.querySelector(`[data-segment-id="${CSS.escape(activeSegmentId)}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [activeSegmentId])
  return { activeSegmentId, setActiveSegmentId }
}
