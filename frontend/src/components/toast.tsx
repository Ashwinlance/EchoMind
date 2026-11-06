import clsx from 'clsx'
import { AlertCircle, CheckCircle2, Info, X } from 'lucide-react'
import { createContext, useCallback, useContext, useState, type ReactNode } from 'react'

type Tone = 'ok' | 'error' | 'info'
interface Toast { id: number; tone: Tone; message: string }

const Ctx = createContext<(tone: Tone, message: string) => void>(() => {})

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([])
  const push = useCallback((tone: Tone, message: string) => {
    const id = Date.now() + Math.random()
    setToasts((t) => [...t, { id, tone, message }])
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), tone === 'error' ? 8000 : 4000)
  }, [])
  return (
    <Ctx.Provider value={push}>
      {children}
      <div className="fixed bottom-4 right-4 z-[60] flex flex-col gap-2 w-[360px] max-w-[calc(100vw-32px)]" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={clsx('flex items-start gap-2.5 rounded-xl border bg-raised px-3.5 py-3 shadow-xl animate-fade-in text-sm',
            t.tone === 'error' ? 'border-danger/40' : 'border-line')}>
            {t.tone === 'ok' && <CheckCircle2 className="size-4 text-ok mt-0.5 shrink-0" />}
            {t.tone === 'error' && <AlertCircle className="size-4 text-danger mt-0.5 shrink-0" />}
            {t.tone === 'info' && <Info className="size-4 text-accent mt-0.5 shrink-0" />}
            <p className="flex-1 break-words">{t.message}</p>
            <button aria-label="Dismiss" onClick={() => setToasts((x) => x.filter((y) => y.id !== t.id))} className="text-faint hover:text-fg"><X className="size-3.5" /></button>
          </div>
        ))}
      </div>
    </Ctx.Provider>
  )
}

export function useToast() {
  const push = useContext(Ctx)
  return {
    ok: (m: string) => push('ok', m),
    error: (e: unknown) => push('error', e instanceof Error ? e.message : String(e)),
    info: (m: string) => push('info', m),
  }
}
