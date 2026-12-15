import { config } from '../config'

/** Return to the current page. Only the globe's public site focus may travel in a fragment. */
export function discordSignInUrl(): string {
  const { pathname, search, hash } = window.location
  const focus = pathname === '/globe.html' && /^#focus=[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(hash)
    ? hash : ''
  return `${config.api.baseUrl}/auth/discord?return_to=${encodeURIComponent(pathname + search + focus)}`
}
