import { useEffect, useState } from 'react'

const neverStop = () => false

/** Calls fetcher now and every `ms` until `stop(data)` is true. */
export function usePoll(fetcher, ms = 1000, stop = neverStop) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    let alive = true
    let timer
    const tick = async () => {
      try {
        const next = await fetcher()
        if (!alive) return
        setData(next)
        setError(null)
        if (stop(next)) return
      } catch (err) {
        if (alive) setError(err)
        if (err?.status === 404) return // the job doesn't exist: stop polling
      }
      if (alive) timer = setTimeout(tick, ms)
    }
    tick()
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [fetcher, ms, stop])

  return { data, error }
}
