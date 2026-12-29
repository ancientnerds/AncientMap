/**
 * The route payload the server injects into every indexed page.
 *
 * The API serves these URLs (/news-archive/…, /sites/…, /research/…,
 * /articles/…) as the real app shell with the content already rendered
 * inside #root by the SSR sidecar. Every type carries its whole payload:
 * the sidecar renders from it, the browser hydrates the same tree from it
 * — no extra request, no loading flash (since Task 16 there is no other
 * renderer this shape could mirror).
 *
 * Read it through seo/RouteContext: the entry calls readInjectedRoute()
 * once and hands the payload to RouteProvider — nothing else touches the
 * window global. Absent when the entry is opened directly, so every
 * consumer must handle undefined.
 *
 * Every type carries raw snake_case rows since the react-ssr cutovers
 * (country/site Tasks 10/11, research/article Tasks 12/13, story/
 * storyArchive Task 14) — display formatting lives in src/seo/, not in
 * the payload.
 */

/**
 * Ein Fußnotenbeleg einer Site-Beschreibung (raw_data.description_citations).
 *
 * `n` ist die Zahl im Text: "… in Egypt [1]." verweist auf n = 1. Die Form
 * stand bis 2026-09-12 sechsmal wörtlich im Code — SitePopup, SiteData, das
 * Route-Payload; benannt gehört sie hierher, weil die Zeile aus dem Payload
 * kommt und alles andere sie nur weiterreicht.
 */
export interface DescriptionCitation {
  n: number
  url: string
  title: string
  domain: string
}

/**
 * How an AI system took part in a site description: raw_data._description_provenance.ai,
 * derived server-side by api/services/description_provenance.py (the one derivation of
 * /api/sites/{id}, the SSR payload and the public API). 'selected': verbatim sentences of the
 * cited Wikipedia revision, chosen and shortened by an AI system. 'generated': text an AI
 * system wrote (translated, restated, or legacy March-2026 text). Absent without provenance.
 */
export type DescriptionAi = 'selected' | 'generated'

/**
 * The CC BY-SA 4.0 section 3(a) attribution of a description adapted from Wikipedia (lanes
 * W, S and T of the 2026-09 remediation): the article, its pinned revision, the licence and
 * the change note. Shown as the line under the description (DescriptionDisclosure).
 */
export interface DescriptionAttribution {
  title: string
  /** The oldid permalink of the pinned revision. */
  url: string
  licence: string
  licenceUrl: string
  /** 'sentences selected and shortened' or 'translated'. */
  changes: string
  /** YYYY-MM-DD of the pinned revision. */
  revisionDate: string | null
}

/**
 * One news story — the raw row fields api/routes/articles_html.py::story_page
 * hands through (react-ssr Task 14): NewsItem columns verbatim plus the
 * video/site joins and _related_stories(). The http(s) source filter, the
 * &t= video deeplink, screenshot absolutization and date formatting are
 * display decisions and live in src/seo/ and StoryPage.
 */
export interface StoryRoute {
  type: 'story'
  id: number
  headline: string
  summary: string
  facts: string[] | null
  /** Never null: public_stories_query filters on post_text IS NOT NULL. */
  post_text: string
  /** Matched site name, else the extractor's raw guess, else ''. */
  site_name: string
  site_id: string
  site_country: string
  /** /sites/{country}/{slug} serves curated sites only — gates the detail link. */
  site_curated: boolean
  site_comparison?: { id: string; question: string }
  /** Feeds the same SiteBadges the cards use. Null when no site matched. */
  site_type: string | null
  site_period_name: string | null
  site_period_start: number | null
  /** Lyra's 1–10 score; drives the same stamp the cards show. */
  significance: number | null
  screenshot_url: string | null
  youtube_url: string
  video_title: string
  channel_name: string
  /** Raw ISO timestamp: video publish date, else item creation. */
  published_at: string
  /** Raw ISO timestamp of the row's creation (naive UTC): the day storyMeta() keys the
   *  Google-only noindex on (owner decisions D141 and O22, 2026-11-10). */
  created_at: string
  news_category: string | null
  /** LLM-derived JSON — only clean http(s) entries may render as links. Title and link
   *  only: the search-result excerpt stays in the database (O22). */
  web_sources: { url?: string | null; title?: string | null }[] | null
  timestamp_seconds: number | null
  speculative_tag: string | null
  /** kind is why the story was picked: site | place | country | topic |
   *  category (api/services/story_related.py, 2026-10-20). */
  related: { slug: string; headline: string; kind: string }[]
}

export interface StoryArchiveRoute {
  type: 'storyArchive'
  page: number
  total_pages: number
  total: number
  /** Archive search term (?q=) — '' on the plain listing. */
  q?: string
  stories: {
    slug: string
    headline: string
    summary: string
    published_at: string
    news_category: string | null
    site_name: string
    channel_name: string
    speculative_tag: string | null
    screenshot_url: string | null
  }[]
}

/**
 * One curated site detail page — the raw unified_sites row (snake_case,
 * api/routes/sites_html.py::site_detail hands it through unchanged) plus
 * _related_content() with ready-built paths. Display formatting (period
 * label, coordinate string) is a display decision and lives in
 * src/seo/display.ts, mirroring the CountryRoute convention.
 */
export interface SiteRoute {
  type: 'site'
  comparison?: Pick<SiteRoute, 'id' | 'name' | 'country' | 'period_name' | 'site_type' | 'lat' | 'lon' | 'source_url'> & {
    question: string
    path: string
  }
  id: string
  name: string
  country: string
  site_type: string | null
  period_name: string | null
  period_start: number | null
  period_end: number | null
  description: string | null
  lat: number | null
  lon: number | null
  source_url: string | null
  /** card_stats enrichment — feeds the interactive SitePopup only. */
  best_wiki_url: string | null
  source_language: string | null
  description_citations: DescriptionCitation[] | null
  /** The description's AI mark and attribution; null without provenance for this text. */
  description_ai: DescriptionAi | null
  description_attribution: DescriptionAttribution | null
  /** The AI mark of the site's card (a lane-WB teaser: 'generated'); null when no card
   *  provenance hashes the card. The card is not on the page - its SiteCard opens it. */
  card_ai: DescriptionAi | null
  /** The site's Wikidata item and English Wikipedia title (site_external_ids), each only
   *  when no other shown curated site carries the same one: the head names them as the
   *  place's identity (sameAs), and a shared value would claim a false one. */
  wikidata_qid: string | null
  enwiki_title: string | null
  alt_names: string[]
  /** Hero from wiki_images with its Commons attribution (licence!). */
  image: {
    /** Percent-encoded site path (encode_path in sites_html.py): used verbatim in <img src>,
     *  og:image and the ImageObject, never encoded a second time. */
    url: string
    author: string | null
    license: string | null
    /** The licence deed, for the ImageObject; null on public-domain files and rows the
     *  credit backfill has not reached. */
    license_url: string | null
    commons_url: string | null
    /** Pixelmasse für `<img width height>` — ohne sie springt das Layout. */
    width: number | null
    height: number | null
    /** The hero's 800 px copy for phones (pipeline/wiki_thumbs.py), for the srcset; null
     *  when the original is not wider than 800 px (utils/heroSrcSet.ts). */
    url_800: string | null
  } | null
  news: { slug: string; headline: string }[]
  /** The public Theo papers that treat the site, newest first: reviewed links
   *  (migration 0031), shown as "Research on this site". Present only when the site has
   *  one (api/routes/sites_html.py), like the parts of a ResearchRoute. */
  papers?: { slug: string; title: string }[]
  links: { title: string | null; url: string; content_type: string | null }[]
  parent: { name: string; path: string } | null
  siblings: { name: string; path: string }[]
}

export interface SitesIndexRoute {
  type: 'sitesIndex'
  countries: { name: string; count: number; path: string }[]
}

/**
 * One raw row of a country listing — snake_case deliberately: the API hands
 * the SQL row dicts through unchanged (api/routes/sites_html.py). Grouping,
 * period span and blurbs are display decisions and live in TypeScript
 * (src/seo/grouping.ts, src/seo/text.ts) since the react-ssr Task 10 cutover.
 */
export interface CountrySite {
  name: string
  /** Site-relative detail path, built server-side by site_path(). */
  path: string
  description: string | null
  site_type: string | null
  period_name: string | null
  period_start: number | null
  /** The local hero thumbnail as a percent-encoded path (encode_path), else the row's
   *  thumbnail_url (an encoded Wikimedia URL): printed verbatim in <img src> and og:image. */
  thumbnail_url: string | null
}

export interface CountryRoute {
  type: 'country'
  country: string
  sites: CountrySite[]
}

/**
 * A YouTube video made from a paper (result_json.videos, registered by
 * `theo_publish --register-video`). The evidence timestamps stay in Python:
 * they arrive as "Video at m:ss" links inside body_html.
 */
export interface ResearchVideo {
  youtube_id: string
  title: string
  /** Raw ISO 8601 publication time on YouTube; date display is a TS decision. */
  published_at: string
  /**
   * Our own studio thumbnail, served from our server:
   * /data/research-images/<request_id>/video_<youtube_id>.jpg (owner decision
   * #13, spec §2.7; pipeline.lyra.theo_publishing.poster_web_path). Null when
   * the video was registered without one: the page then shows the posterless
   * player. Either way nothing is requested from YouTube before the click.
   */
  poster: string | null
}

/** One entry of a paper's public corrections log (result_json.corrections). */
export interface ResearchCorrection {
  /** YYYY-MM-DD. */
  date: string
  text: string
  /** The evidence paragraph (ev-NN) this correction concerns, or null. */
  evidence_id: string | null
  /**
   * True when the correction retired evidence_id: this entry then carries that
   * id itself, so a video description linking #ev-NN lands on the correction.
   * False with an evidence_id: the entry links to the corrected paragraph.
   */
  holds_anchor: boolean
}

/**
 * Who wrote and published a paper (result_json.writer): the source of the
 * visible AI disclosure line (EU AI Act Art. 50(4), studio spec §3.7).
 */
export interface ResearchWriter {
  model: string
  tool: string
  research_model: string
  published: 'automatic' | 'manual'
  human_review: boolean
}

/**
 * One public research paper — the raw paper_summary_kwargs fields the
 * route hands through (api/routes/research_html.py, react-ssr Task 12),
 * plus body_html: the published report rendered by the pipeline's
 * Python-markdown renderer (nh3-sanitized). The markdown renderer stays
 * Python on purpose — React only injects the finished HTML.
 */
export interface ResearchRoute {
  type: 'research'
  slug: string
  title: string
  summary: string | null
  /** published_by; null/absent means the Theo pipeline. */
  author: string | null
  /** Raw ISO timestamp from the row; date display is a TS decision. */
  published_at: string | null
  hero_image_url: string | null
  body_html: string
  /**
   * The parts of a Claude-written paper (studio spec 2026-09-26 §2.7, §3.7).
   * Present only when the paper has them: api/routes/research_html.py adds a
   * key only then, so the payload of every older paper stays byte-identical.
   * Evidence anchors need no field: they are ids inside body_html.
   */
  videos?: ResearchVideo[]
  corrections?: ResearchCorrection[]
  writer?: ResearchWriter
  /**
   * The curated sites the paper treats, in name order, with their page paths (reviewed
   * links, migration 0031). Present only when the paper has one, like the parts above.
   */
  sites?: { name: string; path: string }[]
  /**
   * A research briefing commissioned for a novel (SEO audit 2026-10-08 E1b, owner
   * decision D90): served, but kept out of the index. Present only then.
   */
  noindex?: true
}

/**
 * The research library listing. Since 2026-09-10 it renders Theo's image
 * cards (owner: "the research library should have the cards, not plain
 * headings"), so every paper carries what a card prints — hero, blurb and
 * the parts of its footer line — as raw paper_summary_kwargs fields.
 */
export interface ResearchIndexRoute {
  type: 'researchIndex'
  papers: {
    slug: string
    title: string
    /** card_description — the blurb under the hero. Null when the paper has none. */
    summary: string | null
    /** Hero banner. Null when the paper has none: the card shows the vignette alone. */
    hero_image_url: string | null
    /** published_by; null means the Theo pipeline itself. */
    author: string | null
    /** Raw ISO timestamp; date display is a TS decision. */
    published_at: string | null
    /** Entries of the paper's References section (count_references). */
    cited_sources: number
    word_count: number | null
  }[]
}

/**
 * One weekly journal issue — the raw row fields the route hands through
 * (api/routes/articles_html.py, react-ssr Task 13) plus body_html, the
 * article markdown rendered by the pipeline's Python-markdown renderer
 * (nh3-sanitized). Same contract as ResearchRoute.
 */
export interface ArticleRoute {
  type: 'article'
  slug: string
  /** Row id — the citation popovers read /news/articles/{id}/citations. */
  id: number
  title: string
  summary: string | null
  /** Raw ISO timestamp from the row; date display is a TS decision. */
  published_at: string | null
  /** Journals carry no hero today — og:image falls back to the default. */
  hero_image_url: string | null
  /** The row's own JSONB, null for an issue written before the audit. */
  quality_report: JournalQualityReport | null
  body_html: string
}

/** The pipeline's assessment block (news_articles.quality_report). */
export interface JournalQualityReport {
  assessment_score: number
  assessment_iterations: number
  /**
   * What each check found (pipeline/lyra/journal_assessor.py, Outcome): true for no defect,
   * false for a defect, null for "not checked": the model gave no verdict, so the dimension
   * earned no point. Reports stored before there was a third outcome hold booleans only.
   */
  assessment_dimensions: Record<string, boolean | null>
  fixes_applied: Array<Record<string, unknown>>
  research_clusters: Record<
    string,
    { score: number; sources: number; elapsed: number; status: string }
  >
  total_sources: number
  total_elapsed_seconds: number
}

/**
 * One card on the journal hub. `thumbnail_url` and `reading_minutes` come
 * from Python (pipeline/article_html_renderer.py::journal_thumbnail /
 * reading_minutes) — the same fields the /articles.html listing derived in
 * the browser, so the hub draws the same lead picture whichever URL serves
 * it. `thumbnail_url` is null for an issue without any screenshot.
 */
export interface JournalIndexCard {
  slug: string
  title: string
  summary: string | null
  thumbnail_url: string | null
  /** Raw ISO dates of the covered week; the card formats the range. */
  week_start: string | null
  week_end: string | null
  reading_minutes: number
}

export interface ArticleIndexRoute {
  type: 'articleIndex'
  articles: JournalIndexCard[]
}

/**
 * The homepage payload (landing-live sections, 2026-09-09).
 *
 * Since 2026-09-10 the three sections are portals on the live pages, not
 * lists beside them (owner: "Why do we still have the list of stories,
 * journals and research papers on the right side?"), and since 2026-09-11
 * the paper cards are inside the portal too ("The research paper examples
 * should be inside the portal, not below it") — ResearchIndexRoute carries
 * them. What is left to ship is a count per section and the agent line.
 */
export interface TheoStatus {
  question: string
  started_at: string | null
  sites_found: number
}

export interface LandingRoute {
  type: 'landing'
  /** sources = distinct source ids in unified_sites, the by_source keys of /api/stats. */
  stats: { sites: number; sources: number; stories: number; journals: number; papers: number }
  /** null when there is no issue at all — the section is then not rendered. */
  journals: { total: number } | null
  /** null when no paper is public — the section is then not rendered. */
  papers: { total: number; theo: TheoStatus | null; latest: { slug: string; title: string }[] } | null
}

export type AnRoute =
  | StoryRoute
  | StoryArchiveRoute
  | SiteRoute
  | SitesIndexRoute
  | CountryRoute
  | ResearchRoute
  | ResearchIndexRoute
  | ArticleRoute
  | ArticleIndexRoute
  | LandingRoute
