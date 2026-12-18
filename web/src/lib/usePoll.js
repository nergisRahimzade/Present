import { useEffect, useState } from 'react'

/** Calls fetcher now and every `ms` until `stop(data)` is true. */
export function usePoll(fetcher, ms = 1000, stop = () => false) {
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
      }
      if (alive) timer = setTimeout(tick, ms)
    }
    tick()
    return () => {
      alive = false
      clearTimeout(timer)
    }
    // fetcher/stop change every render; restart only when the interval changes.
  }, [ms])

  return { data, error }
}
