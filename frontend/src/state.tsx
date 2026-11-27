import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { api } from './api'
import type { Config } from './types'

interface AppState { config: Config | null; error: string | null; reload: () => void }
const Ctx = createContext<AppState>({ config: null, error: null, reload: () => {} })

export function AppProvider({ children }: { children: ReactNode }) {
  const [config, setConfig] = useState<Config | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [n, setN] = useState(0)
  useEffect(() => {
    api.config().then((c) => { setConfig(c); setError(null) }).catch((e) => setError(e.message))
  }, [n])
  return <Ctx.Provider value={{ config, error, reload: () => setN((x) => x + 1) }}>{children}</Ctx.Provider>
}

// eslint-disable-next-line react-refresh/only-export-components
export const useApp = () => useContext(Ctx)

/** Poll `fn` every `ms` while the component is mounted (and immediately on deps change). */
// eslint-disable-next-line react-refresh/only-export-components
export function usePoll<T>(fn: () => Promise<T>, ms: number, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [tick, setTick] = useState(0)
  const fnRef = useRef(fn)
  fnRef.current = fn
  useEffect(() => {
    let alive = true
    let timer: ReturnType<typeof setTimeout>
    const run = () => {
      fnRef.current().then((d) => { if (alive) { setData(d); setError(null) } })
        .catch((e) => { if (alive) setError(e.message) })
        .finally(() => { if (alive && ms > 0) timer = setTimeout(run, ms) })
    }
    run()
    return () => { alive = false; clearTimeout(timer) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick, ms])
  return { data, error, refresh: () => setTick((x) => x + 1), setData }
}
