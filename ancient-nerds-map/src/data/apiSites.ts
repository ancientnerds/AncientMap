import { siteRows, toSite, type ApiSite } from './compactSites'
import { toSiteData, type SiteData } from './sites'

/** /sites/search and /sites/random return the same compact site rows. */
export function parseApiSites(data: { sites?: ApiSite[] }): SiteData[] {
  return siteRows(data).map(row => toSiteData(toSite(row)))
}
