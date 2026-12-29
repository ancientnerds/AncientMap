import { shareOrCopy } from '../../utils/share'

/** Journal and paper readers share the native sheet and its clipboard fallback. */
export async function sharePublication(title: string, url: string) {
  try {
    return await shareOrCopy(title, url)
  } catch (error) {
    alert(`Could not copy the link: ${error instanceof Error ? error.message : String(error)}`)
    return 'failed' as const
  }
}
