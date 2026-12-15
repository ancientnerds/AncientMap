import { useState } from 'react'
import { globeUrlForSite } from '../constants/brand'
import { setLocalBookmark, useLocalBookmarks } from '../hooks/useLocalBookmarks'
import { sitePath } from '../seo/meta'
import './LocalBookmarks.css'

export default function LocalBookmarks() {
  const saved = useLocalBookmarks()
  const [failed, setFailed] = useState(false)
  if (!saved.length) return null
  return (
    <section className="local-bookmarks" aria-label="Saved on this device">
      <h2>Saved on this device ({saved.length})</h2>
      <ul>
        {saved.map(({ id, title, country }) => (
          <li key={id}>
            <a href={country ? sitePath(country, title, id) : globeUrlForSite(id)}>{title}</a>
            <button type="button" aria-label={`Remove ${title} from this device`}
              onClick={() => setFailed(!setLocalBookmark(id))}>Remove</button>
          </li>
        ))}
      </ul>
      {failed && <p role="alert">Could not remove this bookmark. Check browser storage.</p>}
    </section>
  )
}
