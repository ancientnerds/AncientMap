import * as THREE from 'three'
import { generateSphereCircle, latLngToPosition } from './geoUtils'

/**
 * Proximity circle and marker helpers for Globe component
 */

export { cartesianToLatLng as pointToLatLng } from './geoMath'

/**
 * Create a proximity circle with filled area on the globe
 * @returns Object containing the circle group and center point
 */
export function createProximityCircle(
  centerLng: number,
  centerLat: number,
  radiusKm: number,
  opacity: number = 0.8
): { circle: THREE.Group; centerPoint: THREE.Vector3 } {
  const circlePoints = generateSphereCircle(centerLng, centerLat, radiusKm)

  // Create the circle outline - bright red
  const lineGeometry = new THREE.BufferGeometry().setFromPoints(circlePoints)
  const lineMaterial = new THREE.LineBasicMaterial({
    color: 0xff4444,
    linewidth: 2,
    transparent: true,
    opacity
  })
  const circle = new THREE.Line(lineGeometry, lineMaterial)
  circle.renderOrder = 15

  // Create filled area - triangles from center to edge
  const centerPoint3D = latLngToPosition(centerLng, centerLat, 1.0025)
  const fillVertices: number[] = []
  for (let i = 0; i < circlePoints.length - 1; i++) {
    fillVertices.push(centerPoint3D.x, centerPoint3D.y, centerPoint3D.z)
    fillVertices.push(circlePoints[i].x, circlePoints[i].y, circlePoints[i].z)
    fillVertices.push(circlePoints[i + 1].x, circlePoints[i + 1].y, circlePoints[i + 1].z)
  }

  const fillGeometry = new THREE.BufferGeometry()
  fillGeometry.setAttribute('position', new THREE.Float32BufferAttribute(fillVertices, 3))
  const fillMaterial = new THREE.MeshBasicMaterial({
    color: 0xff4444,
    transparent: true,
    opacity: opacity * 0.06,
    side: THREE.DoubleSide,
    depthWrite: false
  })
  const fill = new THREE.Mesh(fillGeometry, fillMaterial)
  fill.renderOrder = 14

  // Group circle and fill together
  const group = new THREE.Group()
  group.add(fill)
  group.add(circle)

  return { circle: group, centerPoint: latLngToPosition(centerLng, centerLat) }
}

/**
 * Create a center marker sprite (crosshair)
 */
export function createCenterMarker(
  position: THREE.Vector3,
  opacity: number = 1
): THREE.Sprite & { targetPixels: number } {
  const canvas = document.createElement('canvas')
  canvas.width = 24
  canvas.height = 24
  const ctx = canvas.getContext('2d')!

  // Draw crosshair - 4 lines with gap in center
  ctx.strokeStyle = `rgba(120, 120, 120, ${opacity})`
  ctx.lineWidth = 2
  ctx.beginPath()
  ctx.moveTo(2, 12)
  ctx.lineTo(8, 12)
  ctx.moveTo(16, 12)
  ctx.lineTo(22, 12)
  ctx.moveTo(12, 2)
  ctx.lineTo(12, 8)
  ctx.moveTo(12, 16)
  ctx.lineTo(12, 22)
  ctx.stroke()

  const texture = new THREE.CanvasTexture(canvas)
  const material = new THREE.SpriteMaterial({
    map: texture,
    transparent: true,
    depthTest: false,
  })

  const sprite = new THREE.Sprite(material) as THREE.Sprite & { targetPixels: number }
  sprite.position.copy(position)
  sprite.scale.set(0.025, 0.025, 1)
  sprite.renderOrder = 17
  sprite.targetPixels = 24
  return sprite
}

/**
 * Dispose a THREE.Group and all its children
 */
export function disposeGroup(group: THREE.Group): void {
  group.traverse((child) => {
    if (child instanceof THREE.Mesh || child instanceof THREE.Line) {
      child.geometry?.dispose()
      if (child.material instanceof THREE.Material) {
        child.material.dispose()
      }
    }
  })
}

/**
 * Dispose a THREE.Sprite and its material/texture
 */
export function disposeSprite(sprite: THREE.Sprite): void {
  if (sprite.material instanceof THREE.SpriteMaterial && sprite.material.map) {
    sprite.material.map.dispose()
  }
  sprite.material?.dispose()
}
