/** Confirm copies only when the browser accepts the write. */
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch (error) {
    alert(`Copy failed: ${error instanceof Error ? error.message : String(error)}`)
    return false
  }
}
