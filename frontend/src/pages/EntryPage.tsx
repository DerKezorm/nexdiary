/**
 * One own day, read:. The cover (to change with the picker), the date, the title, the
 * text as it was written, the photos of the day, the tags, the values, who it is shared with (and who sent a heart),
 * the notes of the day folded away, the family question of that date (only for whoever answered it then, as the server
 * decides), and a year ago today. "Bearbeiten" leads into the writing page, "Teilen" opens the dialog, "Seite löschen"
 * asks first and leaves the notes.
 *
 * Below the photos stand the attachments of the day (`components/Attachments.tsx`); their menu also lays photos onto
 * the day ("Fotos dazulegen", several at once, from the device or the own Immich), which never become its cover. A
 * locked day shows its attachments and takes nothing new.
 */
import { ChevronDown, Crop, Heart, ImageIcon, Loader2, Lock, PenLine, Share2, SlidersHorizontal, Sparkles, Trash2 } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'

import { ApiError, diaryApi, familyApi, journalApi, photosApi, photoUrl, sharingApi, type CoverCropValue, type DayPage, type DayShares, type FamilyCard, type ImmichPhoto, type JournalDay, type Note, type Photo, type ValueDef } from '../api/client'
import { Attachments } from '../components/Attachments'
import { Avatar } from '../components/Avatar'
import { ValueScales } from '../components/DayValues'
import { DayFeeling, FeelingChip } from '../components/Feelings'
import { CoverCropDialog } from '../components/CropEditor'
import { DeletePageDialog } from '../components/DeletePage'
import { LockDialog, LockedMark } from '../components/LockDay'
import { Markdown } from '../components/Markdown'
import { useOwnPhotoViewer } from '../components/ownPhotoViewer'
import { useDeletePhotos } from '../components/PhotoDelete'
import { PhotoGallery, PhotoTile } from '../components/PhotoViews'
import { ShareDialog } from '../components/ShareDialog'
import { DeleteAllNotes, NoteActions } from '../components/NoteActions'
import { FamilyOfDay } from '../components/TodayExtras'
import { YearAgo } from '../components/YearAgo'
import { CoverImage, CoverPicker } from '../covers/Cover'
import { addDays, longDate, timeOf, yearBefore } from '../lib/dates'
import { valuesOfDay } from '../lib/dayValues'
import { errorText } from '../lib/errors'
import { fieldOf } from '../lib/feelings'
import { nameOf } from '../lib/people'
import { uploadPhoto } from '../lib/upload'
import { textPhotoIds } from '../lib/markdown'
import { useMentionLink } from '../lib/mentions'
import { useAuth } from '../state/auth'
import { useDayAttachments } from '../state/attachments'
import { useImmichReady } from '../immich/api'
import { DiaryImmichPicker } from '../immich/Picker'
import { useImmichDay } from '../state/immich'

type Loaded = { day: DayPage; notes: Note[]; photos: Photo[]; values: ValueDef[]; shares: DayShares }

export function EntryPage() {
  const { date = '' } = useParams()
  const { t, i18n } = useTranslation()
  // A person from nexfolk mentioned in the page leads to the contact there (V33).
  const mention = useMentionLink()
  const { me } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [data, setData] = useState<Loaded | null>(null)
  const [missing, setMissing] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [raw, setRaw] = useState(false)
  const [share, setShare] = useState(false)
  const [locking, setLocking] = useState(false)
  const [deleting, setDeleting] = useState(false)
  /** The family question of this date, for a person who answered it then; null for everybody else. */
  const [family, setFamily] = useState<FamilyCard | null>(null)
  const [picking, setPicking] = useState(false)
  /** The cut of the cover photo being chosen. */
  const [cropping, setCropping] = useState(false)
  /** The whole collection of the own Immich, to pick the cover from (the cover picker closes for it). */
  const [collection, setCollection] = useState(false)
  const immichReady = useImmichReady()
  const [uploading, setUploading] = useState(false)
  // The photos of the day in the own Immich, asked for only while the cover is being chosen.
  const immich = useImmichDay(date, picking)
  const [yearAgo, setYearAgo] = useState<JournalDay | null>(null)
  const { confirmDelete } = useDeletePhotos()
  const attachments = useDayAttachments(date)
  /** Photos laid onto the day ("Fotos dazulegen"): how far the upload is; the own Immich to pick from. */
  const [adding, setAdding] = useState<{ n: number; total: number } | null>(null)
  const [addingImmich, setAddingImmich] = useState(false)
  /** The scales of the values are open: a rating forgotten on the day is added afterwards, or one changed. */
  const [rating, setRating] = useState(false)

  const load = useCallback(async () => {
    try {
      const [day, notes, photos, values, shares] = await Promise.all([diaryApi.day(date), diaryApi.notes(date), photosApi.list(date), diaryApi.values(), sharingApi.ofDay(date)])
      setData({ day, notes, photos, values, shares })
      setMissing(false)
    } catch (error) {
      if (error instanceof ApiError && (error.code === 'not_found' || error.code === 'date_invalid' || error.code === 'date_in_future')) setMissing(true)
      else setProblem(error instanceof ApiError ? error.code : 'internal_error')
    }
  }, [date])

  /** Who sees the day, after the dialog "Teilen" changed it (a failure leaves the line as it was). */
  const refreshShares = useCallback(async () => {
    const shares = await sharingApi.ofDay(date).catch(() => null)
    if (shares) setData((current) => (current ? { ...current, shares } : current))
  }, [date])

  useEffect(() => {
    setData(null)
    setRaw(false)
    setRating(false)
    void load()
    setFamily(null)
    // Never a reason for the day not to show: without it, the page is as it was.
    familyApi.ofDate(date).then((found) => setFamily(found?.question ? found : null), () => undefined)
    // A year ago today: the newest day before the one after the same calendar day a year earlier, if it is that day.
    setYearAgo(null)
    if (/^\d{4}-\d{2}-\d{2}$/.test(date)) {
      const ago = yearBefore(date)
      journalApi.page(addDays(ago, 1), undefined, 1).then(
        (page) => setYearAgo(page.days[0]?.date === ago ? page.days[0] : null),
        () => undefined,
      )
    }
  }, [date, load])

  /** A rating from 1 to 10, or null to take it back; shown at once, put right if the server refuses. */
  const rate = async (valueId: string, value: number | null) => {
    setData((current) => {
      if (!current) return current
      const values = { ...current.day.values }
      if (value === null) delete values[valueId]
      else values[valueId] = value
      return { ...current, day: { ...current.day, values } }
    })
    try {
      const day = await diaryApi.rate(date, { [valueId]: value })
      setData((current) => (current && current.day.date === day.date ? { ...current, day } : current))
      setProblem(null)
    } catch (error) {
      setProblem(error instanceof ApiError ? error.code : 'internal_error')
      void load()
    }
  }

  /** The feeling of the whole day, like a rating: shown at once, put right if the server refuses. */
  const nameFeeling = async (feeling: string | null) => {
    setData((current) => (current ? { ...current, day: { ...current.day, feeling } } : current))
    try {
      const day = await diaryApi.setDayFeeling(date, feeling)
      setData((current) => (current && current.day.date === day.date ? { ...current, day } : current))
      setProblem(null)
    } catch (error) {
      setProblem(error instanceof ApiError ? error.code : 'internal_error')
      void load()
    }
  }

  const say = (notice: string) => navigate(location.pathname, { replace: true, state: { notice } })

  /** Notes of the day just deleted: said, and the day loaded again (a photo may have gone with them). */
  const notesDeleted = (ids: string[]) => {
    say(t('notes.deleted', { count: ids.length }))
    void load()
  }
  const movedText = (note: Note) => t('today.moved', { day: longDate(note.date, i18n.language, note.date.slice(0, 4) !== date.slice(0, 4)) })

  const setCover = async (cover: string | null, crop: CoverCropValue | null = null) => {
    try {
      // Another cover starts without a cut on the server; the same one keeps its cut unless one is sent (none included).
      const same = cover === data?.day.cover
      const day = await diaryApi.changeDay(date, { cover, ...(cover?.startsWith('photo:') && (crop || same) ? { cover_crop: crop } : {}) })
      setData((current) => (current ? { ...current, day } : current))
    } catch (error) {
      setProblem(error instanceof ApiError ? error.code : 'internal_error')
    }
  }

  const upload = async (file: File) => {
    setUploading(true)
    try {
      const photo = await uploadPhoto(file, date)
      setData((current) => (current ? { ...current, photos: current.photos.some((item) => item.id === photo.id) ? current.photos : [...current.photos, photo] } : current))
      await setCover(`photo:${photo.id}`)
      setPicking(false)
    } catch (error) {
      setProblem(error instanceof ApiError ? error.code : 'internal_error')
    } finally {
      setUploading(false)
    }
  }

  const keepPhoto = (photo: Photo) => setData((current) => (current ? { ...current, photos: current.photos.some((item) => item.id === photo.id) ? current.photos : [...current.photos, photo] } : current))

  /** "Fotos dazulegen": photos for the day, one after the other, never its cover; the cover stays as it is. */
  const addPhotos = async (files: File[]) => {
    if (adding) return
    let added = 0
    setProblem(null)
    try {
      for (const [index, file] of files.entries()) {
        setAdding({ n: index + 1, total: files.length })
        keepPhoto(await uploadPhoto(file, date))
        added += 1
      }
    } catch (error) {
      setProblem(error instanceof ApiError ? error.code : 'internal_error')
    } finally {
      setAdding(null)
      if (added > 0) say(t('attachments.photos.added', { count: added }))
    }
  }

  /** Photos of the own Immich, whenever they were shot, laid onto this day (copied by the dialog); the cover stays. */
  const addedFromImmich = (made: Photo[]) => {
    made.forEach(keepPhoto)
    say(t('attachments.photos.added', { count: made.length }))
  }

  /** A photo of Immich becomes a photo of this day (copied now), then its cover. */
  const takeFromImmich = async (entry: ImmichPhoto): Promise<string | null> => {
    const photo = await immich.take(entry.id)
    if (!photo) return null
    setData((current) => (current ? { ...current, photos: current.photos.some((item) => item.id === photo.id) ? current.photos : [...current.photos, photo] } : current))
    return photo.id
  }

  /** A photo of the whole collection, whenever it was shot, becomes a photo of this day (copied by the dialog) and its
   * cover. */
  const coverFromImmich = async ([photo]: Photo[]) => {
    if (!photo) return
    setData((current) => (current ? { ...current, photos: current.photos.some((item) => item.id === photo.id) ? current.photos : [...current.photos, photo] } : current))
    await setCover(`photo:${photo.id}`)
  }

  /** Asks where the photo is used, then deletes it everywhere (title picture, text, notes) and loads the day again. */
  const removePhoto = async (photo: Photo) => {
    try {
      const result = await confirmDelete([photo.id])
      if (result && result.deleted.length > 0) await load()
    } catch (error) {
      setProblem(error instanceof ApiError ? error.code : 'internal_error')
    }
  }
  const viewOwn = useOwnPhotoViewer(() => void load())

  if (missing)
    return (
      <div className="page pt-10 pb-28 lg:pb-12">
        <p className="text-muted">{t('entry.missing')}</p>
        <Link to={`/tag/${date}/schreiben`} className="mt-4 inline-flex h-11 items-center rounded-full bg-accent-soft px-5 font-semibold text-accent hover:brightness-[0.98]">
          {t('entry.write')}
        </Link>
        {family && (
          <div className="mt-6">
            <FamilyOfDay card={family} />
          </div>
        )}
      </div>
    )
  if (!data) return <div className="page pt-10 pb-28 lg:pb-12">{problem && <p className="text-sm text-bad">{errorText(problem)}</p>}</div>

  const { day, notes, photos, values, shares } = data
  const onNotes = new Set(notes.map((note) => note.photo_id).filter(Boolean))
  const coverPhoto = day.cover.startsWith('photo:') ? day.cover.slice('photo:'.length) : null
  const inText = new Set(textPhotoIds(day.text))
  const dayPhotos = photos.filter((photo) => !photo.on_note && !onNotes.has(photo.id) && photo.id !== coverPhoto && !inText.has(photo.id))
  // A cover taken from the notes goes to whoever the day is shared with, notes or not: the dialog says so.
  const coverFromNotes = coverPhoto !== null && (onNotes.has(coverPhoto) || photos.some((photo) => photo.id === coverPhoto && photo.on_note))
  const rated = values.filter((value) => day.values[value.id] !== undefined)
  const offered = day.locked ? [] : valuesOfDay(values, day.values)
  /** The big view runs through all the photos of this day. */
  const openPhoto = (id: string, opener: HTMLElement) => viewOwn(photos.map((photo) => ({ id: photo.id })), Math.max(0, photos.findIndex((photo) => photo.id === id)), opener)
  const zone = me?.profile?.timezone

  return (
    <div className="page pb-28 lg:pb-12">
      <div className="flex items-center justify-between pt-6 pb-4">
        <Link to="/tagebuch" className="text-sm font-semibold text-muted hover:text-ink">
          {t('entry.back')}
        </Link>
        <div className="flex flex-wrap justify-end gap-2">
          {day.locked ? (
            <LockedMark label className="h-8 px-3.5 text-sm font-semibold text-muted" />
          ) : (
            <>
              <Link to={`/tag/${date}/schreiben`} className="inline-flex h-8 items-center justify-center gap-2 rounded-full px-3.5 text-sm font-semibold text-ink-2 transition hover:bg-sheet-2">
                <PenLine size={15} aria-hidden /> {t('entry.edit')}
              </Link>
              <button type="button" onClick={() => setLocking(true)} className="inline-flex h-8 items-center justify-center gap-2 rounded-full px-3.5 text-sm font-semibold text-ink-2 transition hover:bg-sheet-2">
                <Lock size={15} aria-hidden /> {t('lock.action')}
              </button>
              <button type="button" onClick={() => setDeleting(true)} aria-label={t('entry.delete')} title={t('entry.delete')} className="inline-flex h-8 items-center justify-center gap-2 rounded-full px-3 text-sm font-semibold text-ink-2 transition hover:bg-sheet-2 hover:text-bad">
                <Trash2 size={15} aria-hidden /> <span className="hidden sm:inline" aria-hidden>{t('entry.delete')}</span>
              </button>
            </>
          )}
          <button type="button" onClick={() => setShare(true)} className="inline-flex h-8 items-center justify-center gap-2 rounded-full bg-accent-soft px-3.5 text-sm font-semibold text-accent transition hover:brightness-[0.98]">
            <Share2 size={15} aria-hidden /> {t('entry.share')}
          </button>
        </div>
      </div>
      {problem && <p className="mb-4 text-sm text-bad">{errorText(problem)}</p>}
      <article className="card overflow-hidden">
        <div className="group relative">
          <CoverImage cover={day.cover} crop={day.cover_crop} large className="aspect-[16/8] w-full" />
          {coverPhoto && photos.some((photo) => photo.id === coverPhoto) && (
            <button type="button" onClick={(event) => openPhoto(coverPhoto, event.currentTarget)} className="absolute inset-0 cursor-zoom-in" aria-label={t('photoView.open')} data-cover-open />
          )}
          {!day.locked && (
            <span className="absolute right-3 bottom-3 flex gap-2">
              {coverPhoto && photos.some((photo) => photo.id === coverPhoto) && (
                <button type="button" onClick={() => setCropping(true)} className="inline-flex items-center gap-1.5 rounded-full bg-black/45 px-3 py-1.5 text-xs font-semibold text-white backdrop-blur hover:bg-black/60" data-cover-crop-open>
                  <Crop size={14} aria-hidden /> {t('cover.crop.short')}
                </button>
              )}
              <button type="button" onClick={() => setPicking(true)} className="inline-flex items-center gap-1.5 rounded-full bg-black/45 px-3 py-1.5 text-xs font-semibold text-white backdrop-blur hover:bg-black/60">
                <ImageIcon size={14} aria-hidden /> {t('entry.changeCover')}
              </button>
            </span>
          )}
        </div>
        <div className="px-6 py-8 sm:px-12 sm:py-10">
          <p className="text-sm font-semibold tracking-wide text-muted uppercase">{longDate(day.date, i18n.language, true)}</p>
          <h1 className="mt-1 mb-6 font-display text-3xl font-semibold tracking-tight break-words sm:text-[2.6rem] sm:leading-tight">{day.title || t('journal.untitled')}</h1>
          <Markdown text={day.text} mention={mention} />
          {dayPhotos.length > 0 && (
            <PhotoGallery className="mt-6" photos={dayPhotos.map((photo) => ({ id: photo.id, src: photoUrl(photo.id, true), width: photo.width, height: photo.height }))} alt={t('photos.alt')} onOpen={openPhoto} />
          )}
          {adding && (
            <p role="status" className="mt-4 flex items-center gap-2 text-sm text-muted" data-photos-adding>
              <Loader2 size={15} className="animate-spin" aria-hidden /> {t('attachments.photos.uploading', { n: adding.n, total: adding.total })}
            </p>
          )}
          {(!day.locked || attachments.items.length > 0) && (
            <div className="mt-8 border-t border-line pt-6">
              <Attachments
                date={date}
                items={attachments.items}
                onChange={attachments.update}
                editable={!day.locked}
                onPhotos={day.locked ? undefined : (files) => void addPhotos(files)}
                onImmichPhotos={!day.locked && immichReady ? () => setAddingImmich(true) : undefined}
              />
            </div>
          )}
          <div className="mt-8 flex flex-wrap gap-2">
            {day.tags.map((tag) => (
              <span key={tag} className="max-w-full rounded-full bg-sheet-2 px-3 py-1 text-sm font-semibold break-all text-ink-2">
                #{tag}
              </span>
            ))}
          </div>
        </div>
        {rated.length > 0 && !rating && (
          <div className="grid grid-cols-2 gap-px border-t border-line bg-line sm:grid-cols-4">
            {rated.map((value) => (
              <div key={value.id} className="bg-sheet px-5 py-4">
                <div className="text-xs font-semibold text-muted">{value.name}</div>
                <div className="mt-0.5 flex items-baseline gap-1">
                  <span className="font-display text-2xl font-semibold text-accent">{day.values[value.id]}</span>
                  <span className="text-sm text-muted">/10</span>
                </div>
              </div>
            ))}
          </div>
        )}
        {offered.length > 0 &&
          (rating ? (
            <div className="border-t border-line px-6 py-6 sm:px-12" data-day-values>
              <div className="mb-4 flex items-baseline justify-between gap-3">
                <h2 className="font-display text-lg font-semibold">{t('entry.howWasIt')}</h2>
                <span className="text-sm text-muted">{t('today.voluntary')}</span>
              </div>
              <ValueScales values={offered} rated={day.values} onRate={(valueId, value) => void rate(valueId, value)} />
              <div className="mt-5 flex justify-end">
                <button type="button" onClick={() => setRating(false)} className="inline-flex h-8 items-center justify-center rounded-full bg-accent px-3.5 text-sm font-semibold text-accent-ink shadow-soft transition hover:brightness-105">
                  {t('common.done')}
                </button>
              </div>
            </div>
          ) : (
            <div className="border-t border-line px-6 py-3 sm:px-12">
              <button type="button" onClick={() => setRating(true)} className="inline-flex h-8 items-center justify-center gap-2 rounded-full px-3 text-sm font-semibold text-ink-2 transition hover:bg-sheet-2 -ml-3" data-day-values-open>
                <SlidersHorizontal size={15} aria-hidden /> {rated.length > 0 ? t('entry.ratingsChange') : t('entry.ratingsAdd')}
              </button>
            </div>
          ))}
        {(!day.locked || fieldOf(day.feeling) || notes.some((note) => fieldOf(note.feeling))) && (
          <div className="border-t border-line px-6 py-4 sm:px-12" data-day-feeling>
            <DayFeeling feeling={day.feeling} notes={notes} onChoose={(feeling) => void nameFeeling(feeling)} locked={!!day.locked} timeZone={zone} />
          </div>
        )}
        <div className="border-t border-line px-6 py-4 sm:px-12">
          <div className="flex flex-wrap items-center justify-between gap-3 text-sm text-muted">
            <span className="inline-flex items-center gap-2">
              {shares.people.length ? (
                <>
                  {t('entry.sharedWith')}{' '}
                  {shares.people.map((person) => (
                    <span key={person.id} className="relative inline-flex" title={person.heart ? t('entry.heartFrom', { name: nameOf(person) }) : nameOf(person)}>
                      <Avatar person={person} size={22} />
                      {person.heart && (
                        <span className="absolute -right-1 -bottom-1 flex h-3.5 w-3.5 items-center justify-center rounded-full bg-sheet text-accent" aria-label={t('entry.heartFrom', { name: nameOf(person) })}>
                          <Heart size={9} fill="currentColor" aria-hidden />
                        </span>
                      )}
                    </span>
                  ))}
                </>
              ) : (
                <>
                  <Lock size={14} aria-hidden /> {t('entry.onlyYou')}
                </>
              )}
              {day.locked && day.locked_at && (
                <span className="ml-3 inline-flex items-center gap-1.5" data-locked-since>
                  <Lock size={14} aria-hidden /> {t('lock.since', { date: new Intl.DateTimeFormat(i18n.language, { dateStyle: 'long', timeZone: zone || undefined }).format(new Date(day.locked_at)) })}
                </span>
              )}
            </span>
            {notes.length > 0 && (
              <button type="button" onClick={() => setRaw(!raw)} aria-expanded={raw} className="inline-flex items-center gap-1 font-semibold hover:text-ink">
                {day.written_by === 'ai' && <Sparkles size={13} aria-hidden />} {t('entry.notes')} <ChevronDown size={15} className={raw ? 'rotate-180' : ''} aria-hidden />
              </button>
            )}
          </div>
          {raw && (
            <ul className="mt-3 space-y-2 rounded-xl bg-sheet-2 p-4 text-sm">
              {notes.map((note) => (
                <li key={note.id} className="flex gap-3">
                  <span className="w-10 shrink-0 font-bold text-muted tabular-nums">{timeOf(note.created_at, zone)}</span>
                  <span className="min-w-0 flex-1 text-ink-2">
                    {note.prompt && <span className="block text-xs font-semibold text-muted">{note.prompt}</span>}
                    {note.text && <span className="break-words whitespace-pre-line">{note.text}</span>}
                    {fieldOf(note.feeling) && <FeelingChip feeling={note.feeling} className="mt-1 ml-1.5 align-middle" />}
                    {note.photo_id && <PhotoTile src={photoUrl(note.photo_id, true)} alt={t('photos.alt')} onOpen={(opener) => openPhoto(note.photo_id as string, opener)} className="mt-1.5 h-16 w-24 rounded-lg" imageClassName="h-full w-full" />}
                  </span>
                  <NoteActions
                    note={note}
                    locked={!!day.locked}
                    hasPage
                    className="-my-1"
                    onMoved={(moved) => {
                      say(movedText(moved))
                      void load()
                    }}
                    onDeleted={notesDeleted}
                    onProblem={(error) => setProblem(error instanceof ApiError ? error.code : 'internal_error')}
                  />
                </li>
              ))}
            </ul>
          )}
          {raw && !day.locked && <DeleteAllNotes notes={notes} hasPage className="mt-2" onDeleted={notesDeleted} />}
        </div>
      </article>
      {family && (
        <div className="mt-6">
          <FamilyOfDay card={family} />
        </div>
      )}
      {yearAgo && <YearAgo day={yearAgo} />}
      {deleting && !day.locked && (
        <DeletePageDialog
          date={date}
          shared={shares.people}
          onClose={() => setDeleting(false)}
          onDeleted={async () => {
            setDeleting(false)
            // Today's page gone (after midnight: the day the notes go to): back to "Today", where the day goes on; any
            // other day shows what is left of it.
            const now = await diaryApi.today().catch(() => null)
            if (now?.date === date) navigate('/', { state: { notice: t('entry.deleted') } })
            else {
              say(t('entry.deleted'))
              setData(null)
              void load()
            }
          }}
        />
      )}
      {share && me && (
        <ShareDialog
          owner={me.id}
          date={date}
          coverFromNotes={coverFromNotes}
          onClose={() => {
            setShare(false)
            void refreshShares()
          }}
          onChange={() => void refreshShares()}
        />
      )}
      {locking && (
        <LockDialog
          date={date}
          onClose={() => setLocking(false)}
          onLocked={(locked) => {
            setData((current) => (current ? { ...current, day: locked } : current))
            setLocking(false)
            say(t('lock.done'))
          }}
        />
      )}
      {picking && !day.locked && (
        <CoverPicker
          date={date}
          tags={day.tags}
          photos={photos}
          value={day.cover}
          onChange={(cover) => void setCover(cover)}
          onClose={() => setPicking(false)}
          onUpload={(file) => void upload(file)}
          onDelete={removePhoto}
          uploading={uploading}
          immich={(immich.photos ?? []).filter((entry) => !entry.photo_id || !photos.some((photo) => photo.id === entry.photo_id))}
          taking={immich.taking}
          problem={immich.problem}
          onImmich={takeFromImmich}
          onMoreImmich={
            immichReady
              ? () => {
                  setPicking(false)
                  setCollection(true)
                }
              : undefined
          }
          onCrop={() => {
            setPicking(false)
            setCropping(true)
          }}
        />
      )}
      {cropping && !day.locked && coverPhoto && (
        <CoverCropDialog
          src={photoUrl(coverPhoto, true)}
          value={day.cover_crop ?? null}
          width={photos.find((photo) => photo.id === coverPhoto)?.width}
          height={photos.find((photo) => photo.id === coverPhoto)?.height}
          onClose={() => setCropping(false)}
          onDone={(crop) => {
            setCropping(false)
            void setCover(day.cover, crop)
          }}
        />
      )}
      {collection && !day.locked && (
        <DiaryImmichPicker target={{ date }} single onTaken={(made) => void coverFromImmich(made)} onRefused={say} onClose={() => setCollection(false)} />
      )}
      {addingImmich && !day.locked && (
        <DiaryImmichPicker target={{ date }} onTaken={addedFromImmich} onRefused={say} onClose={() => setAddingImmich(false)} />
      )}
    </div>
  )
}
