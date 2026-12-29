/**
 * useScreenshot - Hook for handling globe screenshot functionality
 *
 * Consolidates:
 * - Screenshot capture with html2canvas
 * - Screenshot mode CSS class toggling
 * - Download link creation
 */

import { useCallback, useRef } from 'react'
import html2canvas from 'html2canvas'

interface UseScreenshotReturn {
  /** Whether this call took a picture. A call during a running capture takes none. */
  handleScreenshot: () => Promise<boolean>
}

export function useScreenshot(): UseScreenshotReturn {
  // Screenshot function - captures entire viewport with current UI state (respects Hide HUD mode)
  const capturing = useRef(false)
  const handleScreenshot = useCallback(async () => {
    if (capturing.current) return false
    capturing.current = true
    // Add screenshot mode (makes tooltips solid/opaque)
    document.body.classList.add('screenshot-mode')

    // Wait for CSS changes to apply
    await new Promise(resolve => setTimeout(resolve, 100))

    try {
      // Capture the entire document body (includes globe, FilterPanel, all UI elements)
      const canvas = await html2canvas(document.body, {
        backgroundColor: '#000000',
        scale: window.devicePixelRatio || 1,
        useCORS: true,
        logging: false,
        width: window.innerWidth,
        height: window.innerHeight,
      })

      // Create download link
      const link = document.createElement('a')
      link.download = `ancient-nerds-${Date.now()}.png`
      link.href = canvas.toDataURL('image/png')
      link.click()
      return true
    } finally {
      // Restore classes
      document.body.classList.remove('screenshot-mode')
      capturing.current = false
    }
  }, [])

  return { handleScreenshot }
}
