/**
 * StoryArticle — one story as an article: headline, meta, video still, body,
 * key facts, site chips, sources and the Art.-50 footnote.
 *
 * Extracted from StoryPage (2026-09-10) so the story markup and its display
 * rules (the http(s) source filter, the &t= video deeplink, the
 * curated-site link gate) have one definition, separate from the page shell
 * around them.
 *
 * `children` is the tail the host slots in BEFORE the AI footnote — the
 * story page puts its "read next" block, the back link and the CommunityCta
 * there, so the disclosure stays the last thing on the page.
 */

import { useEffect, useRef } from 'react'
import { SiteBadges, CountryFlag } from '../metadata'
import ShareButton from '../ShareButton'
import { track } from '../../analytics'
import { hostOf } from '../../utils/hostOf'
import { globeUrlForSite } from '../../constants/brand'
import { isoDate, longDate } from '../../seo/display'
import { absoluteUrl, countryPath, sitePath, storyPath } from '../../seo/meta'
import { youtubeIdOf } from '../theo/paperExtras'
import type { StoryRoute } from '../../types/anRoute'
import AiFootnote from './AiFootnote'
import ThumbsFeedback from '../feedback/ThumbsFeedback'
import InlineVideo from './InlineVideo'
import { splitPostText } from './postText'
import {
  getNewsCategoryLabel,
  getTopicColor,
  getSignificanceColor,
  getSignificanceLabel,
} from './significance'

import '../../styles/story-page.css'

function ComparisonLink({ story, path }: { story: StoryRoute; path: string }) {
  const link = useRef<HTMLAnchorElement>(null)
  useEffect(() => {
    if (!link.current || typeof IntersectionObserver === 'undefined') return
    const observer = new IntersectionObserver(entries => {
      if (entries.some(e => e.isIntersecting)) {
        track('comparison_story_seen', { site: story.site_id, story: story.id })
        observer.disconnect()
      }
    })
    observer.observe(link.current)
    return () => observer.disconnect()
  }, [story.id, story.site_id])
  if (!story.site_comparison) return null
  return (
    <p className="story-comparison">
      <a ref={link} href={`${path}#compare-${story.site_comparison.id}`}
        onClick={() => track('comparison_story', { site: story.site_id, story: story.id })}>
        {story.site_comparison.question}
      </a>
    </p>
  )
}

/** _host_of(): nackter Hostname — Leser beurteilen einen Link an der Domain.
 *  ImageLightbox trug dieselbe Zeile und importiert sie jetzt von hier. Der
 *  einzige Unterschied war `host` statt `hostname`, also ein Port — den
 *  weder eine Story-Quelle noch eine Bildquelle je fuehrt. */

/**
 * Die Video-ID aus der watch-URL — das Payload trägt die URL, keine ID. Ohne
 * ID gibt es nichts einzubetten, dann bleibt das Thumbnail ein reiner Link
 * nach YouTube (kein stiller Fehlschlag, sondern der bisherige Zustand).
 */
/**
 * Der Quellenblock aus den rohen web_sources: erst der [:8]-Schnitt, dann
 * der http(s)-Filter — die Liste ist LLM-derived, ein javascript:-Eintrag
 * darf nie ein href werden (Reihenfolge wie im Python-Payload).
 *
 * Title and link only (owner decisions D141 and O22, 2026-11-10): until then each source
 * also printed the search-result excerpt it was found with, and 696 of 2,541 story pages
 * carried more of those excerpts than text of their own.
 */
function storySources(raw: StoryRoute['web_sources']) {
  return (raw || [])
    .slice(0, 8)
    .filter((s): s is { url: string; title?: string | null } => {
      const url = s?.url
      return typeof url === 'string' && (url.startsWith('http://') || url.startsWith('https://'))
    })
    .map(s => ({
      url: s.url,
      title: s.title || hostOf(s.url),
      host: hostOf(s.url),
    }))
}

interface StoryArticleProps {
  story: StoryRoute
  children?: React.ReactNode
  /** Related stories, placed after the key facts and before the sources. */
  related?: React.ReactNode
}

export default function StoryArticle({ story, related, children }: StoryArticleProps) {
  // post_text is tweet copy: the prose ends with a bare source URL. It reads
  // as dead text mid-article, so it moves down into Sources as a real link.
  const { paragraphs, links: postLinks } = splitPostText(story.post_text)
  const facts = story.facts || []
  const screenshot = absoluteUrl(story.screenshot_url)
  // Sprung zur Videostelle: der Offset war pro Story gespeichert und wurde
  // bis zum Cutover in seo_pages.story_page angehängt.
  const ts = story.timestamp_seconds
  const youtubeUrl =
    story.youtube_url && typeof ts === 'number' && Number.isInteger(ts) && ts > 0
      ? `${story.youtube_url}&t=${ts}s`
      : story.youtube_url
  const videoId = youtubeIdOf(story.youtube_url)
  // Die Detailseite braucht ein Land (Teil der URL) UND eine kuratierte Site —
  // /sites/{country}/{slug} filtert auf source_id = 'ancient_nerds'.
  const sitePagePath =
    story.site_curated && story.site_country && story.site_name && story.site_id
      ? sitePath(story.site_country, story.site_name, story.site_id)
      : ''
  // The tweet's own link belongs with the researched ones, unless it is
  // already in there — no reason to list the same URL twice.
  const researched = storySources(story.web_sources)
  const sources = [
    ...researched,
    ...postLinks
      .filter(url => !researched.some(s => s.url === url))
      .map(url => ({ url, title: hostOf(url) || url, host: hostOf(url) })),
  ]

  return (
    <>
      <h1 className="story-title">{story.headline}</h1>
      {/* Outside the <h1> since 2026-10-20: inside it the raw tag became part
          of the indexed heading ("…anomaliesancient_astronauts", story 5380,
          SEO audit 2026-10-19 tech-9). Same badge, now with the label the
          feed cards show (owner decision 2026-10-20). */}
      {story.speculative_tag && (
        <p className="story-title-tag">
          <span className="story-badge">{getNewsCategoryLabel(story.speculative_tag)}</span>
        </p>
      )}

      {/* Dieselben Metadaten wie auf der Karte, mit denselben Komponenten:
          Flagge, Typ- und Zeitalter-Badge, Kategorie-Label statt rohem
          "remote_sensing", Signifikanz-Stempel. Bis 2026-08-21 zeigte die
          Seite nur Datum und die rohe Kategorie. */}
      <div className="story-meta">
        <time dateTime={isoDate(story.published_at)}>{longDate(story.published_at)}</time>
        {story.site_country && (
          <span className="story-meta-country">
            <CountryFlag country={story.site_country} size="sm" showName />
          </span>
        )}
        {story.news_category && (
          <span
            className="story-tag"
            style={{
              color: getTopicColor(story.news_category),
              borderColor: `${getTopicColor(story.news_category)}55`,
            }}
          >
            {getNewsCategoryLabel(story.news_category)}
          </span>
        )}
        {story.significance != null && story.significance >= 6 && (
          <span
            className="story-significance"
            style={{ color: getSignificanceColor(story.significance) }}
          >
            {getSignificanceLabel(story.significance)}
          </span>
        )}
        {/* Kanonische URL statt window.location — geteilt wird immer die
            öffentliche Story-Seite, egal von wo sie gerade offen ist. */}
        <ShareButton
          className="story-share"
          title={story.headline}
          url={absoluteUrl(storyPath(story.headline, story.id))}
          label="Share"
        />
      </div>

      <SiteBadges
        category={story.site_type}
        period={story.site_period_name}
        periodStart={story.site_period_start}
        size="md"
      />

      {(screenshot || youtubeUrl) && (
        <figure className="story-video">
          {youtubeUrl && videoId ? (
            <InlineVideo
              videoId={videoId}
              startSeconds={story.timestamp_seconds}
              title={story.video_title || story.headline}
              watchUrl={youtubeUrl}
              embedClassName="story-video-embed"
            >
              {play => (
                // Still a real link to YouTube: right-click, middle-click and
                // ctrl-click keep working, a plain click plays it here.
                <a
                  href={youtubeUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className={`story-video-link${screenshot ? '' : ' is-posterless'}`}
                  onClick={e => {
                    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
                    e.preventDefault()
                    play()
                  }}
                >
                  {screenshot && <img src={screenshot} alt={story.video_title || story.headline} width="1280" height="720" fetchPriority="high" />}
                  <span className="story-play" aria-hidden="true">▶</span>
                </a>
              )}
            </InlineVideo>
          ) : youtubeUrl ? (
            <a href={youtubeUrl} target="_blank" rel="noopener noreferrer" className="story-video-link">
              {screenshot && <img src={screenshot} alt={story.video_title || story.headline} width="1280" height="720" fetchPriority="high" />}
              <span className="story-play" aria-hidden="true">▶</span>
            </a>
          ) : (
            screenshot && <img src={screenshot} alt={story.video_title || story.headline} width="1280" height="720" fetchPriority="high" />
          )}
          {(story.video_title || story.channel_name) && (
            <figcaption>
              Source:{' '}
              {youtubeUrl ? (
                <a href={youtubeUrl} target="_blank" rel="noopener noreferrer">
                  {story.video_title || 'video'}
                </a>
              ) : (
                story.video_title
              )}
              {story.channel_name && ` by ${story.channel_name}`}
            </figcaption>
          )}
        </figure>
      )}

      {/* The site right under the video: below the facts and the body, 1 of 657
          readers who came from search went on to the site page (SEO audit
          2026-10-08; owner decision 2026-10-09). */}
      {story.site_name && (
        <div className="story-site">
          <h2>Site mentioned</h2>
          {sitePagePath && story.site_comparison && (
            <ComparisonLink path={sitePagePath} story={story} />
          )}
          <div className="story-chips">
            {sitePagePath ? (
              <a className="story-chip" href={sitePagePath}>📄 {story.site_name}</a>
            ) : (
              <span className="story-chip is-plain">📍 {story.site_name}</span>
            )}
            {/* Ohne kuratierte Detailseite endete der Block hier als toter
                Text. Die Länderseite existiert für jede Site mit Land und
                führt den Leser weiter statt zurück zu Google. Seit 2026-10-20
                auch neben der Detailseite: der Länder-Hub schickte 15 von 69
                Suchlandern weiter auf Ortsseiten (SEO-Audit 2026-10-19
                traffic-14), die Story mit kuratierter Site verlinkte ihn nie
                (Owner-Entscheidung 2026-10-20). */}
            {story.site_country && (
              <a className="story-chip" href={countryPath(story.site_country)}>
                🗺️ More sites in {story.site_country}
              </a>
            )}
            {/* The detail page needs a country, the globe only needs the id —
                bulk-imported sites often lack a country. */}
            {story.site_id && (
              <a className="story-chip" href={globeUrlForSite(story.site_id)}>
                🌍 Show on the globe
              </a>
            )}
          </div>
        </div>
      )}

      {/* No summary paragraph. news_items.summary is not written prose —
          summarizer.py composes it as headline + the first three facts
          joined with spaces, so it repeated the H1 verbatim and then the
          "Key facts" list two blocks further down. Nothing was lost by
          dropping it; the field still feeds the JSON-LD description. */}

      <div className="story-body">
        {paragraphs.map((p, i) => (
          <p key={i}>{p}</p>
        ))}
      </div>

      {facts.length > 0 && (
        <>
          <h2>Key facts</h2>
          <ul className="story-facts">
            {facts.map((f, i) => (
              <li key={i}>{f}</li>
            ))}
          </ul>
        </>
      )}

      {related}

      {sources.length > 0 && (
        <div className="story-sources">
          <h2>Sources</h2>
          {sources.map((s, i) => (
            <div className="story-source" key={i}>
              <a href={s.url} target="_blank" rel="noopener nofollow">{s.title}</a>
              {/* Ohne Titel IST der Titel schon der Host (storySources) —
                  dann stand er zweimal nebeneinander. */}
              {s.host && s.host !== s.title && (
                <span className="story-source-host">{s.host}</span>
              )}
            </div>
          ))}
        </div>
      )}

      <ThumbsFeedback
        prompt="story_end"
        target={String(story.id)}
        question="Was this story useful?"
        placeholder="What was missing?"
        extra={{ story: story.id, site: story.site_id || undefined }}
      />

      {children}

      {/* Disclosure belongs on the page (EU AI Act Art. 50) but not as a
          banner above the story — a quiet footnote does the same job. */}
      <AiFootnote />
    </>
  )
}
