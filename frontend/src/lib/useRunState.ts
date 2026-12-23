import { useState } from 'react'

/** Whether something is running: a single file, a model load or a batch. */
export function useRunState(jobRunning: boolean) {
  const [busy, setBusy] = useState(false), [modelLoading, setModelLoading] = useState(false), [pollingPaused, setPollingPaused] = useState(false)
  // Reported by the batch queue, so a single-file run cannot start while a batch is still going.
  const [batchRunning, setBatchRunning] = useState(false)
  const isProcessing = busy || jobRunning || modelLoading || batchRunning
  return { busy, setBusy, modelLoading, setModelLoading, pollingPaused, setPollingPaused, batchRunning, setBatchRunning, isProcessing }
}
export type RunState = ReturnType<typeof useRunState>
