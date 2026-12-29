import { shareOrCopy, type ShareOptions } from '../../utils/share'

/** Stories, journals, papers and sites share the native sheet and its clipboard fallback. */
export async function sharePublication(title: string, url: string, options?: ShareOptions) {
  try {
    return await shareOrCopy(title, url, options)
  } catch (error) {
    alert(`Could not copy the link: ${error instanceof Error ? error.message : String(error)}`)
    return 'failed' as const
  }
}
