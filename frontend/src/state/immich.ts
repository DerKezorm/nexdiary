/**
 * The photos of one day in the own Immich, for the cover picker, or (`mode: 'recent'`, for "Today") what was uploaded
 * lately, newest upload first: Immich often receives a phone's photos hours late, so the shots of today are not yet
 * there when the day is. Asked for only while `enabled`, the account's Immich connected (the shared module immich) and
 * the suggestions not switched off in the profile, never kept anywhere but here. Without Immich the list is null and
 * nothing is said; when Immich does not answer, `away` says so quietly and everything else goes on.
 */
import { useCallback, useEffect, useRef, useState } from 'react'

import { ApiError, immichApi, type ImmichPhoto, type Photo } from '../api/client'
import { useImmich } from '../immich/api'
import { useAuth } from './auth'

/** Answers that only mean "no Immich here": the page shows none and says nothing. */
const ABSENT = new Set(['immich_off', 'immich_no_address', 'immich_not_allowed', 'immich_not_connected', 'immich_suggest_off'])

export function useImmichDay(date: string | undefined, enabled = true, mode: 'day' | 'recent' = 'day') {
  const { me } = useAuth()
  const immich = useImmich()
  const [photos, setPhotos] = useState<ImmichPhoto[] | null>(null)
  const [away, setAway] = useState(false)
  const [taking, setTaking] = useState<string | null>(null)
  const [problem, setProblem] = useState<{ code: string; values: Record<string, unknown> } | null>(null)
  const busy = useRef(false)
  /** Whether there is a connected Immich at all (even with the suggestions switched off): null until known. */
  const connected = immich === null ? null : immich.state === 'connected'
  const suggest = me?.profile.immich_suggest !== false

  useEffect(() => {
    if (!date || !enabled || !connected || !suggest) {
      setPhotos(null)
      return
    }
    let alive = true
    ;(mode === 'recent' ? immichApi.lately(date) : immichApi.day(date)).then(
      (day) => {
        if (!alive) return
        setPhotos(day.photos)
        setAway(false)
      },
      (error) => {
        if (!alive) return
        setPhotos(null)
        // Not there at all is no news; there but not answering is said, quietly.
        setAway(!(error instanceof ApiError && ABSENT.has(error.code)))
      },
    )
    return () => {
      alive = false
    }
  }, [date, enabled, mode, connected, suggest])

  /** Takes a photo for the day (copied now, once); the photo, or null when the server refused (said in `problem`). */
  const take = useCallback(
    async (asset: string, note = false): Promise<Photo | null> => {
      if (busy.current || !date) return null
      busy.current = true
      setTaking(asset)
      setProblem(null)
      try {
        const photo = await immichApi.take(asset, { date, note })
        if (!note) setPhotos((current) => current && current.map((entry) => (entry.id === asset ? { ...entry, photo_id: photo.id } : entry)))
        return photo
      } catch (error) {
        setProblem({ code: error instanceof ApiError ? error.code : 'internal_error', values: error instanceof ApiError ? error.values : {} })
        return null
      } finally {
        busy.current = false
        setTaking(null)
      }
    },
    [date],
  )

  return { photos, away, connected, taking, problem, take }
}

export type ImmichDayState = ReturnType<typeof useImmichDay>
