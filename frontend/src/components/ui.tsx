import clsx from 'clsx'
import { Loader2, X } from 'lucide-react'
import { useEffect, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from 'react'

type Variant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'accent'

export function Button({
  variant = 'secondary', size = 'md', loading, icon, className, children, disabled, ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: 'sm' | 'md' | 'lg'; loading?: boolean; icon?: ReactNode }) {
  return (
    <button
      {...rest}
      disabled={disabled || loading}
      className={clsx(
        'inline-flex items-center justify-center gap-2 rounded-lg font-medium transition-colors select-none whitespace-nowrap',
        'disabled:opacity-45 disabled:cursor-not-allowed',
        size === 'sm' && 'h-8 px-3 text-[13px]',
        size === 'md' && 'h-9 px-3.5 text-sm',
        size === 'lg' && 'h-11 px-5 text-sm',
        variant === 'primary' && 'bg-fg text-bg hover:bg-white',
        variant === 'accent' && 'bg-accent text-black hover:bg-accent-strong',
        variant === 'secondary' && 'bg-raised text-fg border border-line hover:bg-hover hover:border-line-strong',
        variant === 'ghost' && 'text-muted hover:text-fg hover:bg-hover',
        variant === 'danger' && 'bg-danger/10 text-danger border border-danger/30 hover:bg-danger/20',
        className,
      )}
    >
      {loading ? <Loader2 className="size-4 animate-spin" /> : icon}
      {children}
    </button>
  )
}

export function Card({ className, children, ...rest }: { className?: string; children: ReactNode } & React.HTMLAttributes<HTMLDivElement>) {
  return <div {...rest} className={clsx('rounded-xl border border-line bg-panel', className)}>{children}</div>
}

export function CardHeader({ title, subtitle, action, icon }: { title: ReactNode; subtitle?: ReactNode; action?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-3 px-5 pt-4 pb-3">
      <div className="flex items-center gap-2.5 min-w-0">
        {icon && <span className="text-muted">{icon}</span>}
        <div className="min-w-0">
          <h3 className="text-sm font-semibold truncate">{title}</h3>
          {subtitle && <p className="text-xs text-muted mt-0.5">{subtitle}</p>}
        </div>
      </div>
      {action}
    </div>
  )
}

export function Badge({ tone = 'default', children, className }: { tone?: 'default' | 'accent' | 'ok' | 'warn' | 'danger' | 'violet'; children: ReactNode; className?: string }) {
  return (
    <span className={clsx(
      'inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-medium border whitespace-nowrap',
      tone === 'default' && 'bg-raised border-line text-muted',
      tone === 'accent' && 'bg-accent/10 border-accent/25 text-accent',
      tone === 'ok' && 'bg-ok/10 border-ok/25 text-ok',
      tone === 'warn' && 'bg-warn/10 border-warn/25 text-warn',
      tone === 'danger' && 'bg-danger/10 border-danger/25 text-danger',
      tone === 'violet' && 'bg-accent-2/10 border-accent-2/25 text-accent-2',
      className,
    )}>{children}</span>
  )
}

export function Field({ label, hint, children, className }: { label: ReactNode; hint?: ReactNode; children: ReactNode; className?: string }) {
  // The hint sits outside <label> so it is not folded into the control's accessible name.
  return (
    <div className={clsx('block', className)}>
      <label className="block">
        <span className="block text-xs font-medium text-muted mb-1.5">{label}</span>
        {children}
      </label>
      {hint && <p className="text-[11px] text-faint mt-1">{hint}</p>}
    </div>
  )
}

const inputBase = 'w-full rounded-lg bg-raised border border-line text-sm text-fg placeholder:text-faint focus:outline-none focus:border-line-strong focus:ring-2 focus:ring-accent/20 transition'

export function Input(props: InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={clsx(inputBase, 'h-9 px-3', props.className)} />
}

export function Textarea(props: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...props} className={clsx(inputBase, 'px-3 py-2.5 resize-y leading-relaxed', props.className)} />
}

export function Select({ options, className, ...rest }: SelectHTMLAttributes<HTMLSelectElement> & { options: { value: string; label: string; disabled?: boolean }[] }) {
  return (
    <select {...rest} className={clsx(inputBase, 'h-9 px-2.5 appearance-none bg-[url("data:image/svg+xml;utf8,<svg xmlns=%27http://www.w3.org/2000/svg%27 width=%2712%27 height=%2712%27 viewBox=%270 0 24 24%27 fill=%27none%27 stroke=%27%239a9aa4%27 stroke-width=%272%27><path d=%27m6 9 6 6 6-6%27/></svg>")] bg-no-repeat bg-[right_10px_center] pr-8', className)}>
      {options.map((o) => <option key={o.value} value={o.value} disabled={o.disabled}>{o.label}</option>)}
    </select>
  )
}

export function Slider({ label, value, min, max, step = 0.01, onChange, format, left, right, disabled }: {
  label: string; value: number; min: number; max: number; step?: number; onChange: (v: number) => void
  format?: (v: number) => string; left?: string; right?: string; disabled?: boolean
}) {
  return (
    <div className={clsx(disabled && 'opacity-40 pointer-events-none')}>
      <div className="flex justify-between items-baseline mb-2">
        <span className="text-xs font-medium text-muted">{label}</span>
        <span className="text-xs tabular-nums text-fg">{format ? format(value) : value.toFixed(2)}</span>
      </div>
      <input type="range" aria-label={label} className="w-full" min={min} max={max} step={step} value={value}
        onChange={(e) => onChange(parseFloat(e.target.value))} />
      {(left || right) && (
        <div className="flex justify-between text-[10px] text-faint mt-1"><span>{left}</span><span>{right}</span></div>
      )}
    </div>
  )
}

export function Toggle({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label?: ReactNode }) {
  return (
    <label className="inline-flex items-center gap-2.5 cursor-pointer select-none">
      <button type="button" role="switch" aria-checked={checked} onClick={() => onChange(!checked)}
        className={clsx('relative h-5 w-9 rounded-full transition-colors', checked ? 'bg-accent' : 'bg-line-strong')}>
        <span className={clsx('absolute top-0.5 size-4 rounded-full bg-white transition-all', checked ? 'left-[18px]' : 'left-0.5')} />
      </button>
      {label && <span className="text-sm">{label}</span>}
    </label>
  )
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { value: T; label: ReactNode }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="inline-flex rounded-lg bg-raised border border-line p-0.5">
      {tabs.map((t) => (
        <button key={t.value} type="button" onClick={() => onChange(t.value)}
          className={clsx('px-3 h-7 text-[13px] rounded-md transition-colors', value === t.value ? 'bg-hover text-fg shadow-sm' : 'text-muted hover:text-fg')}>
          {t.label}
        </button>
      ))}
    </div>
  )
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={clsx('animate-spin text-muted', className ?? 'size-4')} />
}

export function EmptyState({ icon, title, body, action }: { icon: ReactNode; title: string; body?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center text-center py-12 px-6">
      <div className="size-11 rounded-xl bg-raised border border-line grid place-items-center text-muted mb-3">{icon}</div>
      <p className="text-sm font-medium">{title}</p>
      {body && <p className="text-xs text-muted mt-1 max-w-sm">{body}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  )
}

export function PageHeader({ title, description, actions, badge }: { title: string; description?: ReactNode; actions?: ReactNode; badge?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-4 mb-6">
      <div>
        <div className="flex items-center gap-2">
          <h1 className="text-[22px] font-semibold tracking-tight">{title}</h1>
          {badge}
        </div>
        {description && <p className="text-sm text-muted mt-1 max-w-2xl">{description}</p>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  )
}

export function Modal({ open, onClose, title, children, footer, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  useEffect(() => {
    if (!open) return
    const h = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [open, onClose])
  if (!open) return null
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/60 backdrop-blur-sm p-4 animate-fade-in" onMouseDown={onClose}>
      <div role="dialog" aria-modal aria-label={title} onMouseDown={(e) => e.stopPropagation()}
        className={clsx('w-full rounded-2xl border border-line bg-panel shadow-2xl max-h-[90vh] flex flex-col', wide ? 'max-w-3xl' : 'max-w-lg')}>
        <div className="flex items-center justify-between px-5 py-4 border-b border-line">
          <h2 className="text-[15px] font-semibold">{title}</h2>
          <button onClick={onClose} aria-label="Close" className="text-muted hover:text-fg"><X className="size-4" /></button>
        </div>
        <div className="p-5 overflow-y-auto">{children}</div>
        {footer && <div className="px-5 py-3.5 border-t border-line flex justify-end gap-2">{footer}</div>}
      </div>
    </div>
  )
}

export function ProgressBar({ value, className }: { value: number; className?: string }) {
  return (
    <div className={clsx('h-1.5 rounded-full bg-line overflow-hidden', className)}>
      <div className="h-full brand-gradient transition-all duration-300" style={{ width: `${Math.max(2, Math.min(100, value * 100))}%` }} />
    </div>
  )
}

export function Stat({ label, value, sub }: { label: string; value: ReactNode; sub?: ReactNode }) {
  return (
    <div>
      <p className="text-xs text-muted">{label}</p>
      <p className="text-lg font-semibold tabular-nums mt-0.5">{value}</p>
      {sub && <p className="text-[11px] text-faint mt-0.5">{sub}</p>}
    </div>
  )
}
