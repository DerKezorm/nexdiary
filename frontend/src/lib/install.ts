/**
 * Installing nexdiary as an app (the web app's own question of the browser): the browser offers it once, early, with
 * `beforeinstallprompt`; this keeps the event from the start (imported by `main.tsx`) for the card "Auf diesem Gerät
 * installieren" (Settings › Connections).
 */
import { useEffect, useState } from 'react'

type PromptEvent = Event & { prompt: () => Promise<void> }

let offered: PromptEvent | null = null
const listeners = new Set<() => void>()

function tell(): void {
  for (const listener of listeners) listener()
}

if (typeof window !== 'undefined') {
  window.addEventListener('beforeinstallprompt', (event) => {
    event.preventDefault()
    offered = event as PromptEvent
    tell()
  })
  window.addEventListener('appinstalled', () => {
    offered = null
    tell()
  })
}

/** The browser's question, once; afterwards the browser decides when it offers it again. */
export async function install(): Promise<void> {
  const event = offered
  offered = null
  tell()
  if (event) await event.prompt()
}

function standalone(): boolean {
  if (typeof window === 'undefined') return false
  const nav = navigator as Navigator & { standalone?: boolean }
  return Boolean(nav.standalone) || (typeof window.matchMedia === 'function' && window.matchMedia('(display-mode: standalone)').matches)
}

/** Whether the browser offers its question now, whether this is an iPhone or iPad, and whether it runs installed. */
export function usePwa(): { installable: boolean; ios: boolean; standalone: boolean } {
  const [, again] = useState(0)
  useEffect(() => {
    const listener = () => again((value) => value + 1)
    listeners.add(listener)
    return () => {
      listeners.delete(listener)
    }
  }, [])
  const agent = typeof navigator === 'undefined' ? '' : navigator.userAgent
  const ios = /iPhone|iPad|iPod/.test(agent) || (/Macintosh/.test(agent) && typeof navigator !== 'undefined' && navigator.maxTouchPoints > 1)
  return { installable: offered !== null, ios, standalone: standalone() }
}
