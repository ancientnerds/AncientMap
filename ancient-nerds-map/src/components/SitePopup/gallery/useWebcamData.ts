import { useCallback } from 'react'
import type { UnifiedGalleryItem } from '../types'
import { fetchWebcams, filterByProximity, getThumbnailUrl, getPageUrl } from '../../../data/webcams'
import { useGalleryRequest } from './useGalleryRequest'
import { validCoordinatePair } from '../../../utils/coordinateParser'

interface UseWebcamDataOptions {
  lat: number
  lng: number
  isOffline: boolean
}

export function useWebcamData({ lat, lng, isOffline }: UseWebcamDataOptions) {
  const load = useCallback(async () => {
    const nearby = filterByProximity(await fetchWebcams(), lat, lng)
    return nearby.map((w): UnifiedGalleryItem => ({
      id: `webcam-${w.id}`,
      thumb: getThumbnailUrl(w.skylineId),
      full: getThumbnailUrl(w.skylineId),
      title: w.name,
      source: 'skyline_webcam',
      original: {
        webcamId: w.id,
        skylineId: w.skylineId,
        slug: w.slug,
        pageUrl: getPageUrl(w.slug),
        lat: w.lat,
        lon: w.lon,
        region: w.region,
        flag: w.flag,
        timezone: w.timezone,
        distanceKm: w.distanceKm,
      },
    }))
  }, [lat, lng])

  return useGalleryRequest(!isOffline && validCoordinatePair(lat, lng) ? load : null)
}
