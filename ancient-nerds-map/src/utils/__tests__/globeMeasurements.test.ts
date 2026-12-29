import { expect, it } from 'vitest'
import { GEO } from '../../config/globeConstants'
import { cartesianToLatLng, haversineDistance, latLngToCartesian } from '../geoMath'
import { createGreatCircleArc, getArcMidpoint, latLngToPoint } from '../measurementHelpers'
import { createProximityCircle, disposeGroup, pointToLatLng } from '../proximityHelpers'

it('positions a short measurement label over the date line, not at Greenwich', () => {
  const midpoint = getArcMidpoint(179.999, 10, -179.999, 10)
  expect(Math.abs(cartesianToLatLng(midpoint).lng)).toBeCloseTo(180, 6)
  expect(midpoint.length()).toBeCloseTo(1.02, 6)
})

it('uses the same eastern longitude for proximity and measurement points', () => {
  const { circle, centerPoint } = createProximityCircle(30, 55, 10)
  try {
    expect(pointToLatLng(centerPoint).lng).toBeCloseTo(30)
    expect(latLngToPoint(30, 55).distanceTo(centerPoint)).toBeLessThan(1e-10)
    expect(centerPoint.distanceTo(latLngToCartesian(55, 30, 1.003))).toBeLessThan(1e-10)
  } finally {
    disposeGroup(circle)
  }
})

it('reports half a circumference for antipodes even if the haversine rounds above one', () => {
  expect(haversineDistance(8, 0, -8, 180)).toBeCloseTo(Math.PI * GEO.EARTH_RADIUS_KM, 5)
})

it('draws a continuous semicircle and keeps the label on it for opposite points', () => {
  const arc = createGreatCircleArc(0, 8, 180, -8, 16)
  expect(arc[16].distanceTo(latLngToPoint(180, -8))).toBeLessThan(1e-10)
  expect.soft(arc[8].distanceTo(getArcMidpoint(0, 8, 180, -8, 1.003))).toBeLessThan(1e-10)
  for (let i = 1; i < arc.length; i++) {
    expect(arc[i - 1].angleTo(arc[i])).toBeCloseTo(Math.PI / 16, 5)
  }
})

it('keeps the midpoint on the measurement arc and each point on the globe', () => {
  const arc = createGreatCircleArc(12, 31, -116, 22)
  const midpoint = getArcMidpoint(12, 31, -116, 22, 1.003)
  expect(midpoint.distanceTo(arc[(arc.length - 1) / 2])).toBeLessThan(1e-10)
  for (const point of arc) expect(point.length()).toBeCloseTo(1.003)
})
