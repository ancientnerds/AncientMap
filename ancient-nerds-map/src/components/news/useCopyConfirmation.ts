import { useEffect, useRef, useState } from 'react'

const CONFIRMATION_MS = 1500

/** "Copied" speaks for the newest attempt alone. An earlier one can neither
 *  end its confirmation nor stand in for it when it fails. */
export function useCopyConfirmation<Args extends unknown[]>(
  write: (...args: Args) => Promise<boolean>, visibleMs = CONFIRMATION_MS,
) {
  const [copied, setCopied] = useState(false)
  const timer = useRef<number>()
  const attempt = useRef(0)
  useEffect(() => () => {
    attempt.current++
    window.clearTimeout(timer.current)
  }, [])

  async function run(...args: Args) {
    const current = ++attempt.current
    window.clearTimeout(timer.current)
    setCopied(false)
    if (!await write(...args) || attempt.current !== current) return
    setCopied(true)
    timer.current = window.setTimeout(() => setCopied(false), visibleMs)
  }

  return { copied, run }
}
