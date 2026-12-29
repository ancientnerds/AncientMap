import { useState, useEffect, useRef } from 'react'
import { config } from '../config'
import { getPeriodColor } from '../data/sites'
import PageHeader from '../components/layout/PageHeader'
import AiNoticeBanner from '../components/layout/AiNoticeBanner'
import LibraryCard from '../components/library/LibraryCard'
import LibraryDetailCard from '../components/library/LibraryDetailCard'
import type { LibrarySource, LibraryPeriod, LibraryPeriodData, LibraryStats, LibrarySearchResponse } from '../types/library'
import '../styles/library.css'

const INITIAL_SHOW = 12

type Load<T> =
  | { status: 'idle' | 'loading' | 'failed'; data?: undefined }
  | { status: 'ready'; data: T }

interface PeriodSection {
  meta: LibraryPeriod
  content: Load<LibraryPeriodData>
  expanded: boolean
}

async function libraryData<T>(url: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(url, { signal })
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  return response.json()
}

export default function LibraryPage() {
  const [periods, setPeriods] = useState<PeriodSection[] | 'loading' | 'failed'>('loading')
  const [stats, setStats] = useState<Load<LibraryStats>>({ status: 'loading' })
  const [{ searchQuery, activeType, debounce }, setFilter] = useState({
    searchQuery: '', activeType: null as string | null, debounce: false,
  })
  const [search, setSearch] = useState<Load<LibrarySearchResponse>>({ status: 'idle' })
  const isSearchActive = !!(searchQuery.trim() || activeType)
  const [selectedSource, setSelectedSource] = useState<LibrarySource | null>(null)
  const sectionRefs = useRef<Map<string, HTMLDivElement>>(new Map())

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    libraryData<LibraryPeriod[]>('/data/library/index.json', signal)
      .then(index => {
        if (!signal.aborted) setPeriods(index.map(meta => ({ meta, content: { status: 'idle' }, expanded: false })))
      })
      .catch(() => { if (!signal.aborted) setPeriods('failed') })

    libraryData<LibraryStats>('/data/library/stats.json', signal)
      .then(data => {
        if (!data.by_type || !Number.isInteger(data.total_sources) || !Number.isInteger(data.period_count)) {
          throw new Error('Invalid library statistics')
        }
        if (!signal.aborted) setStats({ status: 'ready', data })
      })
      .catch(() => { if (!signal.aborted) setStats({ status: 'failed' }) })
    return () => controller.abort()
  }, [])

  // Sections unmount in search mode. Observe the new elements on return.
  useEffect(() => {
    if (isSearchActive || !Array.isArray(periods)) return
    const observers: IntersectionObserver[] = []
    const update = (slug: string, content: Load<LibraryPeriodData>) => {
      setPeriods(prev => Array.isArray(prev)
        ? prev.map(s => s.meta.slug === slug ? { ...s, content } : s)
        : prev)
    }
    for (const section of periods) {
      const { slug } = section.meta
      const el = sectionRefs.current.get(slug)
      if (!el || section.content.status !== 'idle') continue

      const observer = new IntersectionObserver(entries => {
        if (!entries[0]?.isIntersecting) return
        observer.disconnect()
        update(slug, { status: 'loading' })
        libraryData<LibraryPeriodData>(`/data/library/periods/${slug}.json`)
          .then(data => {
            if (data.slug !== slug || !Array.isArray(data.sources)) throw new Error('Invalid library period')
            update(slug, { status: 'ready', data })
          })
          .catch(() => update(slug, { status: 'failed' }))
      }, { rootMargin: '300px' })
      observer.observe(el)
      observers.push(observer)
    }
    return () => observers.forEach(o => o.disconnect())
  }, [periods, isSearchActive])

  // The timer and the request both belong to one query and type filter.
  useEffect(() => {
    if (!isSearchActive) {
      setSearch({ status: 'idle' })
      return
    }
    const controller = new AbortController()
    const { signal } = controller
    const run = async () => {
      const params = new URLSearchParams({ page_size: '50' })
      if (searchQuery.trim()) params.set('q', searchQuery.trim())
      if (activeType) params.set('type', activeType)
      try {
        const data = await libraryData<LibrarySearchResponse>(`${config.api.baseUrl}/library/search?${params}`, signal)
        if (!Array.isArray(data.items) || !Number.isInteger(data.total)) throw new Error('Invalid search response')
        if (!signal.aborted) setSearch({ status: 'ready', data })
      } catch {
        if (!signal.aborted) setSearch({ status: 'failed' })
      }
    }
    setSearch({ status: 'loading' })
    const timer = debounce ? setTimeout(run, 300) : undefined
    if (!debounce) void run()
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [searchQuery, activeType, debounce, isSearchActive])

  const toggleExpand = (slug: string) => {
    setPeriods(prev => Array.isArray(prev)
      ? prev.map(s => s.meta.slug === slug ? { ...s, expanded: !s.expanded } : s)
      : prev)
  }

  return (
    <div className="library-page">
      <PageHeader currentPage="library" speechBubble="Every source and citation from our Stories, Journals, and Research — organized by period">
        <span className="page-header-title">Library</span>
      </PageHeader>

      <AiNoticeBanner message="Stories, journals, and research papers in this library are AI-generated. Always verify with original sources." />

      <div className="library-content">
        {/* Search bar */}
        <div className="library-search-bar">
          <svg className="library-search-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <circle cx="11" cy="11" r="8" /><path d="M21 21l-4.35-4.35" />
          </svg>
          <input
            type="text"
            className="library-search-input"
            placeholder="Search sources..."
            value={searchQuery}
            onChange={e => setFilter({ searchQuery: e.target.value, activeType, debounce: true })}
          />
          {searchQuery && (
            <button className="library-search-clear" onClick={() => setFilter({ searchQuery: '', activeType: null, debounce: false })}>&times;</button>
          )}
        </div>

        {/* Stats + filter chips — single row on desktop */}
        <div className="library-toolbar">
          {stats.data && !isSearchActive && (
            <span className="library-stats-bar">
              {stats.data.total_sources.toLocaleString()} sources across {stats.data.period_count} periods in {Object.keys(stats.data.by_type).length} categories
            </span>
          )}
          {stats.status === 'failed' && !isSearchActive && (
            <span className="library-stats-bar">Statistics unavailable.</span>
          )}
          <div className="library-filter-chips">
            {['story', 'journal', 'research', 'site'].map(type => (
              <button
                key={type}
                className={`library-filter-chip${activeType === type ? ' active' : ''}`}
                onClick={() => setFilter({ searchQuery, activeType: activeType === type ? null : type, debounce: false })}
              >
                {type === 'story' ? 'Stories' : type === 'journal' ? 'Journals' : type === 'research' ? 'Research' : 'Sites'}
                {stats.data && <span className="library-filter-chip-count">{stats.data.by_type[type] ?? 0}</span>}
              </button>
            ))}
          </div>
        </div>

        {/* Search results mode */}
        {isSearchActive && (
          <div className="library-search-results">
            {search.status === 'loading' && <div className="library-stats-bar">Searching...</div>}
            {search.data && (
              <>
                <div className="library-stats-bar">
                  {search.data.total.toLocaleString()} results{searchQuery && ` for "${searchQuery}"`}{activeType && ` in ${activeType}`}
                </div>
                <div className="library-card-grid">
                  {search.data.items.map(source => (
                    <LibraryCard key={source.id} source={source} onClick={() => setSelectedSource(source)} />
                  ))}
                </div>
                {search.data.items.length === 0 && <div className="library-empty">No sources found.</div>}
              </>
            )}
            {search.status === 'failed' && (
              <div className="library-empty">Search unavailable. Try browsing by period instead.</div>
            )}
          </div>
        )}

        {/* Browse mode — period sections */}
        {!isSearchActive && Array.isArray(periods) && periods.map(section => (
          <div
            key={section.meta.slug}
            className="library-period-section"
            ref={el => {
              if (el) sectionRefs.current.set(section.meta.slug, el)
              else sectionRefs.current.delete(section.meta.slug)
            }}
          >
            <div className="library-period-header" style={{ borderBottomColor: getPeriodColor(section.meta.period) + '40' }}>
              <h2 className="library-period-title" style={{ color: getPeriodColor(section.meta.period) }}>{section.meta.period}</h2>
              <span className="library-period-count">{section.meta.count} sources</span>
            </div>

            {section.content.status === 'failed' && (
              <div className="library-empty">Sources for this period are unavailable.</div>
            )}
            {section.content.status === 'loading' && (
              <div className="library-loading">Loading...</div>
            )}

            {section.content.data && (
              <>
                <div className="library-card-grid">
                  {(section.expanded ? section.content.data.sources : section.content.data.sources.slice(0, INITIAL_SHOW))
                    .map(source => (
                      <LibraryCard key={source.id} source={source} onClick={() => setSelectedSource(source)} />
                    ))
                  }
                </div>
                {section.content.data.sources.length > INITIAL_SHOW && (
                  <button className="library-show-more" onClick={() => toggleExpand(section.meta.slug)}>
                    {section.expanded
                      ? 'Show less'
                      : `Show all ${section.content.data.sources.length} sources`
                    }
                  </button>
                )}
              </>
            )}
          </div>
        ))}

        {!isSearchActive && periods === 'loading' && <div className="library-loading">Loading...</div>}
        {!isSearchActive && periods === 'failed' && (
          <div className="library-empty">Library index unavailable. Try searching for a source.</div>
        )}
        {!isSearchActive && Array.isArray(periods) && periods.length === 0 && (
          <div className="library-empty">No library data available yet.</div>
        )}
      </div>

      {/* Detail overlay */}
      {selectedSource && (
        <LibraryDetailCard source={selectedSource} onClose={() => setSelectedSource(null)} />
      )}
    </div>
  )
}
