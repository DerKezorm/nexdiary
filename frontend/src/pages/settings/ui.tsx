/**
 * Building blocks of before that pages outside the settings still use (buttons, tabs, segments, the line of an outcome);
 * the settings themselves are built from the ui kit (`vendor/nexui`).
 */
import type { LucideIcon } from 'lucide-react'
import { useCallback, useState, type ReactNode } from 'react'

import { ApiError } from '../../api/client'
import { errorText } from '../../lib/errors'

/** The buttons of the settings: one primary per card, the others quiet; `danger` for what cannot be taken back. */
export function Button({
  children,
  onClick,
  busy = false,
  primary = false,
  danger = false,
  small = false,
  type = 'button',
  disabled = false,
  label,
  className = '',
}: {
  children: ReactNode
  onClick?: () => void
  busy?: boolean
  primary?: boolean
  danger?: boolean
  small?: boolean
  type?: 'button' | 'submit'
  disabled?: boolean
  label?: string
  className?: string
}) {
  const look = primary ? 'bg-accent text-accent-ink hover:brightness-105' : danger ? 'border border-bad/40 text-bad hover:bg-bad/10' : 'border border-line text-ink-2 hover:bg-sheet-2'
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={busy || disabled}
      aria-label={label}
      className={`inline-flex items-center justify-center gap-2 rounded-full font-semibold transition disabled:opacity-50 ${small ? 'h-8 px-3.5 text-xs' : 'h-10 px-4 text-sm'} ${look} ${className}`}
    >
      {busy ? '…' : children}
    </button>
  )
}

/** One line under a card: what went wrong, or that it worked. */
export function Feedback({ problem, done = null, values }: { problem: string | null; done?: string | null; values?: Record<string, unknown> }) {
  // Nothing at all while there is nothing to say: an empty line would add its gap to the card.
  if (!problem && !done) return null
  return (
    <div aria-live="polite">
      {problem && (
        <p role="alert" className="rounded-xl border border-bad/40 bg-bad/10 px-3 py-2 text-sm text-bad">
          {errorText(problem, values)}
        </p>
      )}
      {done && (
        <p role="status" className="text-sm font-semibold text-accent">
          ✓ {done}
        </p>
      )}
    </div>
  )
}

/** Runs a change, remembers whether it worked; the card shows it with `Feedback`. */
// eslint-disable-next-line react-refresh/only-export-components
export function useAction() {
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)
  /** What the server said along with the problem (a limit, a number), for the sentence. */
  const [values, setValues] = useState<Record<string, unknown>>({})
  const run = useCallback(async (work: () => Promise<unknown>, success?: string): Promise<boolean> => {
    setBusy(true)
    setProblem(null)
    setValues({})
    setDone(null)
    try {
      await work()
      if (success) setDone(success)
      return true
    } catch (error) {
      setProblem(error instanceof ApiError ? error.code : 'internal_error')
      setValues(error instanceof ApiError ? error.values : {})
      return false
    } finally {
      setBusy(false)
    }
  }, [])
  const clear = useCallback(() => {
    setProblem(null)
    setDone(null)
  }, [])
  return { busy, problem, values, done, run, clear }
}

export type Tab<T extends string> = { value: T; label: string; icon?: LucideIcon }

/** A row of round tabs. `under`: a second row below the first, tied to it by a line on the left. Wraps when narrow. */
export function TabRow<T extends string>({ tabs, active, onChange, under = false, label }: { tabs: Tab<T>[]; active: T; onChange: (value: T) => void; under?: boolean; label?: string }) {
  return (
    <div
      role="tablist"
      aria-label={label}
      className={`scroll-x -mx-4 flex items-center gap-2 overflow-x-auto px-4 pb-1 sm:mx-0 sm:flex-wrap sm:overflow-visible sm:px-0 sm:pb-0 ${under ? 'border-l-2 border-accent/40 pl-4' : ''}`}
    >
      {tabs.map(({ value, label: name, icon: Icon }) => {
        const on = value === active
        return (
          <button
            key={value}
            type="button"
            role="tab"
            aria-selected={on}
            onClick={() => onChange(value)}
            ref={(element) => {
              // A tab out of sight on a phone (the link points at the last one) is brought into view.
              if (on && element && typeof element.scrollIntoView === 'function') element.scrollIntoView({ block: 'nearest', inline: 'center' })
            }}
            className={`inline-flex shrink-0 items-center gap-2 rounded-full border font-semibold transition ${under ? 'px-3.5 py-1.5 text-sm' : 'px-4 py-2 text-sm'} ${
              on ? 'border-accent/50 bg-accent-soft text-accent' : 'border-line bg-sheet text-ink-2 hover:text-ink'
            }`}
          >
            {Icon && <Icon size={16} aria-hidden />}
            {name}
          </button>
        )
      })}
    </div>
  )
}

/** A choice of a few, as a pill with segments. */
export function Segment<T extends string>({ options, value, onChange, label }: { options: { value: T; label: string }[]; value: T; onChange: (value: T) => void; label?: string }) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex flex-wrap rounded-full border border-line bg-sheet-2/60 p-1 text-sm font-semibold">
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          role="radio"
          aria-checked={value === option.value}
          onClick={() => onChange(option.value)}
          className={`rounded-full px-3.5 py-1.5 ${value === option.value ? 'bg-sheet text-ink shadow-sm' : 'text-muted hover:text-ink'}`}
        >
          {option.label}
        </button>
      ))}
    </div>
  )
}

// eslint-disable-next-line react-refresh/only-export-components
export function saveAsFile(name: string, data: Blob) {
  const url = URL.createObjectURL(data)
  const link = document.createElement('a')
  link.href = url
  link.download = name
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}
