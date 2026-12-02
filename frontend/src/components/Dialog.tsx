import { X } from 'lucide-react'
import { useEffect, useRef, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'

/** A dialog over the page: from below on a phone, in the middle on a larger screen. Escape and the scrim
 * close it, focus starts inside and comes back afterwards. `above`: over everything, also over the big view of a photo
 * (drawn into the body, outside the page behind, which stands still while that view is open). `full`: the whole screen
 * on a phone (a letter written in the editor), as usual from the size of a tablet on. While the big view of a photo
 * stands over the dialog, Escape is that view's. Escape in a search field with words (ui `SearchField`) empties the
 * field and leaves the dialog open; the next Escape closes it. */
export function Dialog({ title, onClose, children, wide = false, above = false, full = false }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean; above?: boolean; full?: boolean }) {
  const { t } = useTranslation()
  const panel = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null
    const first = panel.current?.querySelector<HTMLElement>('input, textarea, select, button:not([data-close])')
    first?.focus()
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (!above && document.querySelector('[data-lightbox]')) return
        // The kit's search field with words empties itself first (ui 1.5.0); the next Escape closes the dialog.
        const target = e.target
        if (target instanceof HTMLInputElement && target.value && target.closest('[data-part="search-field"]')) return
        e.stopPropagation()
        onClose()
      }
    }
    window.addEventListener('keydown', key, true)
    return () => {
      window.removeEventListener('keydown', key, true)
      before?.focus?.()
    }
  }, [onClose, above])
  const dialog = (
    <div className={`fixed inset-0 ${above ? 'z-[70]' : 'z-50'} flex items-end justify-center bg-scrim p-0 sm:items-center sm:p-6`} onPointerDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={panel} role="dialog" aria-modal="true" aria-label={title} className={`card rise w-full overflow-auto rounded-b-none p-6 sm:max-h-[92dvh] sm:rounded-b-[1.25rem] ${full ? 'h-[100dvh] max-h-[100dvh] rounded-none px-4 pt-[max(1rem,env(safe-area-inset-top))] sm:h-auto sm:rounded-t-[1.25rem] sm:p-6' : 'max-h-[92dvh]'} ${wide ? 'max-w-3xl' : 'max-w-lg'}`}>
        <div className="mb-4 flex items-center justify-between">
          <h2 className="font-display text-xl font-semibold">{title}</h2>
          <button type="button" data-close onClick={onClose} className="rounded-full p-2 text-muted hover:bg-sheet-2" aria-label={t('common.close')}>
            <X size={18} />
          </button>
        </div>
        {children}
      </div>
    </div>
  )
  return above ? createPortal(dialog, document.body) : dialog
}
