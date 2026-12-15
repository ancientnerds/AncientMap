import type { GateChoice } from '../analytics/globeAbandon'
import { FallbackLinkRows, GLOBE_ICON, GlobeFallbackScreen } from './globeFallbackLinks'

/**
 * The phone gate of /globe.html (text unchanged since before the
 * globe-load work): phones and small screens see it before the globe, with
 * links to the mobile-friendly pages and, on a row of its own, a button that
 * continues to the globe.
 * Every control reports its choice (App tracks it as globe_gate).
 */
export default function PhoneGate({ onChoice, focusSiteId }: {
  onChoice: (choice: GateChoice) => void
  focusSiteId?: string | null
}) {
  const focused = focusSiteId && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(focusSiteId)
  return (
    <GlobeFallbackScreen
      message="The 3D globe is optimized for desktop browsers."
      hint={focused ? 'Read about this site or continue to the globe.' : 'Explore our mobile-friendly pages below, or continue to the globe.'}
    >
      {!focused && <FallbackLinkRows onChoice={onChoice} />}
      <div className="mobile-actions-row">
        {focused && <a className="mobile-action-btn" href={`/globe.html?site=${focusSiteId}`} onClick={() => onChoice('site')}>Site and sources</a>}
        <button
          className="mobile-action-btn mobile-action-globe"
          onClick={() => onChoice('globe')}
        >
          {GLOBE_ICON}
          3D Globe
        </button>
      </div>
      {focused && <FallbackLinkRows onChoice={onChoice} />}
    </GlobeFallbackScreen>
  )
}
