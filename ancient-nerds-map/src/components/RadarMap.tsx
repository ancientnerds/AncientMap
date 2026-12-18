import { useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import { CAMERA, UI } from '../config/globeConstants'
import { GLOBE_LAYER_KEYS } from '../config/vectorLayers'
import { useGlobeRefs } from '../hooks/globe/createGlobeRefs'
import type { GlobeRefs } from '../hooks/globe/types'
import { useTextureLoading } from '../hooks/globe/useTextureLoading'
import { createFrontLineMaterial } from '../shaders/globe'
import { initializeScene } from './Globe/rendering/sceneInit'
import { cleanupPoints, createSitePoints, type SitesRendererResult } from './Globe/rendering/sitesRenderer'
import { createLayerParser, loadVectorLayer, type VectorRendererContext } from './Globe/rendering/vectorRenderer'
import { nearestRadarSite, projectRadarSites, radarSites, type RadarPosition } from './radarProjection'
import { shouldSweep, sweepIndex, sweptIds } from './radarSweep'
import './RadarGlobe.css'

export interface RadarMapItem {
  id: string
  display_name: string
  enrichment_status: string
  enrichment_score: number | null
  country: string | null
  site_type: string | null
  period_name: string | null
  lat: number | null
  lon: number | null
  location_conflict?: boolean
  mention_count: number
  event_kind: 'new_place' | 'new_evidence'
}

interface RadarMapProps {
  items: RadarMapItem[]
  highlightId: string | null
  selectedId: string | null
  scan: boolean
  onHoverItem: (id: string | null) => void
  onPinItem: (id: string) => void
  onViewport: (ids: Set<string>) => void
}

const noop = () => {}
const palette = { new_place: '#58e1ce', new_evidence: '#f7be68' }

// Use the same WebGL scene, vector worker, dark relief, star field, point clouds
// and shaders as Globe. The dashboard, catalogue loader and global camera input
// belong to the full page. All sizing, input and picking here are pane-local.
function mountGlobe(
  pane: HTMLDivElement, marker: HTMLDivElement, refs: GlobeRefs,
  props: { current: RadarMapProps }, fail: () => void, ready: () => void,
) {
  const handles = new AbortController()
  const { signal } = handles
  const stop = () => { if (!signal.aborted) fail() }
  refs.warpProgress.current = 1
  refs.splashDone.current = true
  const sceneData = initializeScene(pane, {
    initialPosition: [19, 34],
    refs: {
      webglContextLostRef: refs.webglContextLost, needsLabelReloadRef: refs.needsLabelReload,
      isPageVisibleRef: refs.isPageVisible, warpProgressRef: refs.warpProgress,
      warpTargetCameraPosRef: refs.warpTargetCameraPos, warpInitialCameraPosRef: refs.warpInitialCameraPos,
      basemapMeshRef: refs.basemapMesh, basemapBackMeshRef: refs.basemapBackMesh,
      basemapSectionMeshes: refs.basemapSectionMeshes, shaderMaterialsRef: refs.shaderMaterials,
      starsRef: refs.stars, logoSpriteRef: refs.logoSprite, logoMaterialRef: refs.logoMaterial,
      logoAnimationStartedRef: refs.logoAnimationStarted, labelGroupRef: refs.labelGroup, splashDoneRef: refs.splashDone,
    },
    setGpuName: noop, setSoftwareRendering: noop, setSceneReady: noop,
    onContextLost: stop, onContextRestored: noop, onStartError: stop,
  })
  const { renderer, camera, scene, controls, globe, starMaterial } = sceneData
  refs.scene.current = { renderer, camera, scene, controls, globe, points: null, backPoints: null, shadowPoints: null }
  const canvas = renderer.domElement
  canvas.setAttribute('aria-label', 'Radar globe. Drag to rotate and scroll or pinch to zoom.')
  canvas.tabIndex = 0
  for (const mesh of [globe, sceneData.basemapMesh, sceneData.basemapBackMesh, ...sceneData.sectionMeshes]) {
    mesh.scale.setScalar(1)
  }
  starMaterial.uniforms.uGlobeScale.value = 1
  camera.position.copy(refs.warpTargetCameraPos.current!)
  controls.enableRotate = true
  controls.rotateSpeed = CAMERA.ROTATE_SPEED
  controls.enablePan = false
  controls.minDistance = CAMERA.MIN_DISTANCE
  controls.update()

  const parser = createLayerParser()
  const ctx: VectorRendererContext = {
    sceneRef: refs.scene, shaderMaterialsRef: refs.shaderMaterials,
    frontLineLayersRef: refs.frontLineLayers, backLineLayersRef: refs.backLineLayers,
    fadeManagerRef: refs.fadeManager, detailLevelRef: refs.detailLevel, layerLabelsRef: refs.layerLabels,
    allLabelMeshesRef: refs.allLabelMeshes, updateGeoLabelsRef: refs.updateGeoLabels,
    vectorLayersRef: refs.vectorLayers, satelliteModeRef: refs.satelliteMode, layerLoadIdsRef: refs.layerLoadIds,
    globeLayerTiersRef: refs.globeLayerTiers, failedLayersRef: refs.failedLayers,
    setIsLoadingLayers: noop, setLayersLoaded: noop, parseLayer: parser.parse, signal, onStartError: stop,
  }

  const beam = new THREE.LineLoop(
    new THREE.BufferGeometry().setFromPoints(Array.from({ length: 256 }, (_, i) => {
      const t = i * Math.PI / 128
      return new THREE.Vector3(Math.cos(t), Math.sin(t), 0).multiplyScalar(1.004)
    })),
    createFrontLineMaterial(0x58e1ce, 0.6),
  )
  beam.renderOrder = 12
  refs.shaderMaterials.current.push(beam.material)
  globe.add(beam)
  const motion = matchMedia('(prefers-reduced-motion: reduce)')
  // Use the same subsolar position as the main globe. Daily and hourly
  // changes need only be recalculated once a minute for our smaller pane.
  const sunlight = new THREE.Vector3()
  let sunMinute = -1
  let angle = 0
  let frame = 0
  let last = 0
  let visible = true
  let dirty = true
  let moving = true
  let lastViewport: Set<string> | null = null
  let screen = new Map<string, RadarPosition>()
  let cloud: SitesRendererResult | null = null
  let hover: string | null = null
  let lastSelection: string | null = null
  let index = sweepIndex([])
  const byId = new Map<string, number>()
  const glow = new Map<string, number>()
  const move = () => { moving = true; request() }
  const invalidate = () => { dirty = true; request() }
  function request() {
    if (!frame && visible && !document.hidden && !signal.aborted && !refs.webglContextLost.current) {
      frame = requestAnimationFrame(render)
    }
  }
  const resize = () => {
    const { clientWidth: w, clientHeight: h } = pane
    if (!w || !h) return
    renderer.setSize(w, h)
    camera.aspect = w / h
    move()
  }
  controls.addEventListener('change', move)
  const observer = new ResizeObserver(resize)
  observer.observe(pane)
  const visibility = new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting
    if (visible) resize()
    else { cancelAnimationFrame(frame); frame = 0 }
  })
  visibility.observe(pane)
  document.addEventListener('visibilitychange', invalidate, { signal })
  motion.addEventListener('change', invalidate, { signal })
  resize()

  // Update the viewport only after the actual projection changes, never on a scan tick.
  function project() {
    camera.updateMatrixWorld()
    screen = cloud ? projectRadarSites(cloud.validSites, cloud.positions3D, camera, pane.clientWidth, pane.clientHeight) : new Map()
    if (!lastViewport || screen.size !== lastViewport.size || [...screen.keys()].some(id => !lastViewport!.has(id))) {
      lastViewport = new Set(screen.keys())
      props.current.onViewport(lastViewport)
    }
  }
  function mark() {
    const id = hover ?? props.current.highlightId ?? props.current.selectedId
    const point = id ? screen.get(id) : null
    marker.hidden = !point
    if (point && id) {
      marker.style.left = point.x + 'px'
      marker.style.top = point.y + 'px'
      const name = marker.firstElementChild as HTMLElement
      const title = cloud?.validSites[byId.get(id)!]?.title ?? ''
      if (name.textContent !== title) name.textContent = title
      name.hidden = !hover
      name.style.left = Math.max(100 - point.x, Math.min(0, pane.clientWidth - 100 - point.x)) + 'px'
    }
  }

  function paint(id: string, factor: number) {
    const i = byId.get(id)
    if (!cloud || i == null) return
    const color = cloud.frontPoints.geometry.getAttribute('color')
    const rgb = cloud.baseColors
    color.setXYZ(i, rgb[i * 3] * factor, rgb[i * 3 + 1] * factor, rgb[i * 3 + 2] * factor)
    color.needsUpdate = true
  }
  function render(now: number) {
    frame = 0
    if (signal.aborted || !visible || document.hidden || !pane.clientWidth || !pane.clientHeight || refs.webglContextLost.current) return
    const scan = shouldSweep(props.current.scan, motion.matches, document.hidden, visible)
    const elapsed = Math.min(now - last, 100)
    if (!dirty && !moving && !scan && !glow.size) return
    if (!dirty && !moving && elapsed < 40) { request(); return }
    last = now
    const selected = props.current.selectedId
    if (selected !== lastSelection) {
      lastSelection = selected
      const i = selected ? byId.get(selected) : undefined
      if (cloud && selected && i != null && !screen.has(selected)) {
        const distance = camera.position.length()
        camera.position.fromArray(cloud.positions3D, 3 * i).setLength(distance)
        moving = true
      }
    }
    const updateProjection = moving
    moving = false
    dirty = false
    controls.update()
    const distance = camera.position.length()
    const zoom = (CAMERA.MAX_DISTANCE - distance) / (CAMERA.MAX_DISTANCE - CAMERA.MIN_DISTANCE)
    if (updateProjection || moving) {
      // Keep the entire planet in the narrower dimension at rest.
      const halfFov = THREE.MathUtils.degToRad((54 - 51 * zoom) / 2)
      camera.fov = 2 * THREE.MathUtils.radToDeg(Math.atan(Math.tan(halfFov) / Math.min(1, camera.aspect)))
      camera.updateProjectionMatrix()
      project()
    }
    mark()
    beam.visible = scan
    if (scan) {
      const next = angle + elapsed * 0.03
      for (const id of sweptIds(index, angle, next)) glow.set(id, now)
      angle = next % 180
      beam.rotation.y = THREE.MathUtils.degToRad(angle)
    }
    for (const [id, at] of glow) {
      const t = scan ? Math.max(0, 1 - (now - at) / 850) : 0
      paint(id, 1 + t * 1.8)
      if (!t) glow.delete(id)
    }
    const minute = Math.floor(Date.now() / 60000)
    if (minute !== sunMinute) {
      sunMinute = minute
      const date = new Date()
      const day = Math.floor((date.getTime() - Date.UTC(date.getUTCFullYear(), 0, 0)) / 86400000)
      const latitude = 23.44 * Math.sin((2 * Math.PI / 365) * (day - 81))
      const longitude = (12 - date.getUTCHours() - date.getUTCMinutes() / 60) * 15
      sunlight.setFromSphericalCoords(1, THREE.MathUtils.degToRad(90 - latitude), THREE.MathUtils.degToRad(longitude + 90))
    }
    starMaterial.uniforms.uCameraDist.value = distance
    for (const material of refs.shaderMaterials.current) {
      const u = material.uniforms
      u.uCameraPos?.value.copy(camera.position)
      u.uSunDirection?.value.copy(sunlight)
      if (u.uCameraDist) u.uCameraDist.value = distance
      if (u.uHideBackside) u.uHideBackside.value = THREE.MathUtils.smoothstep(zoom, 0.60, 0.70)
      if (u.uSize) u.uSize.value = UI.DEFAULT_DOT_SIZE * renderer.getPixelRatio() * (1 + zoom)
      if (u.uTime) u.uTime.value = motion.matches ? 0 : (now / 1000) % 2
    }
    renderer.render(scene, camera)
    if (moving || scan) request()
  }

  function pick(e: PointerEvent) {
    const box = canvas.getBoundingClientRect()
    return nearestRadarSite(screen, e.clientX - box.left, e.clientY - box.top, e.pointerType === 'touch' ? 18 : 10)
  }
  function highlight(id: string | null) {
    if (id === hover) return
    hover = id
    canvas.style.cursor = id ? 'pointer' : 'grab'
    props.current.onHoverItem(id)
    invalidate()
  }
  let down: PointerEvent | null = null
  canvas.addEventListener('pointermove', e => {
    if (!e.buttons && e.pointerType !== 'touch') highlight(pick(e))
    else highlight(null)
  }, { signal })
  canvas.addEventListener('pointerleave', () => highlight(null), { signal })
  canvas.addEventListener('pointerdown', e => { down = e.isPrimary && e.button === 0 ? e : null }, { signal })
  canvas.addEventListener('pointercancel', () => { down = null }, { signal })
  canvas.addEventListener('pointerup', e => {
    if (down?.pointerId === e.pointerId && Math.hypot(down.clientX - e.clientX, down.clientY - e.clientY) < 6) {
      const id = pick(e)
      if (id) props.current.onPinItem(id)
    }
    down = null
  }, { signal })
  canvas.addEventListener('keydown', e => {
    const pos = new THREE.Spherical().setFromVector3(camera.position)
    switch (e.key) {
      case 'ArrowLeft': pos.theta -= 0.1; break
      case 'ArrowRight': pos.theta += 0.1; break
      case 'ArrowUp': pos.phi = Math.max(0.01, pos.phi - 0.1); break
      case 'ArrowDown': pos.phi = Math.min(Math.PI - 0.01, pos.phi + 0.1); break
      case '+': case '=': pos.radius -= 0.1; break
      case '-': pos.radius += 0.1; break
      default: return
    }
    e.preventDefault()
    camera.position.setFromSpherical(pos)
    controls.update()
    move()
  }, { signal })

  void Promise.all(GLOBE_LAYER_KEYS.map(key => loadVectorLayer(key, ctx))).then(() => {
    if (signal.aborted) return
    invalidate()
    // The shared FadeManager animates the material independently of the sweep.
    const end = window.setTimeout(invalidate, 700)
    signal.addEventListener('abort', () => clearTimeout(end), { once: true })
  })
  ready()
  return {
    invalidate,
    update(items: RadarMapItem[]) {
      if (cloud) {
        for (const points of [cloud.frontPoints, cloud.backPoints, cloud.shadowPoints]) cleanupPoints(points, refs.shaderMaterials.current)
      }
      glow.clear()
      byId.clear()
      highlight(null)
      index = sweepIndex(items)
      cloud = createSitePoints({
        sites: radarSites(items), filterMode: 'source', sourceColors: palette, countryColors: {},
        dotSize: UI.DEFAULT_DOT_SIZE, contextIsOffline: false, cachedSourceIds: new Set(),
        isSatelliteMode: false, dotsAnimationComplete: true,
      })
      if (cloud) {
        refs.shaderMaterials.current.push(cloud.frontMaterial, cloud.backMaterial, cloud.shadowMaterial)
        globe.add(cloud.backPoints, cloud.shadowPoints, cloud.frontPoints)
        cloud.validSites.forEach((site, i) => byId.set(site.id, i))
      }
      move()
    },
    dispose() {
      handles.abort()
      sceneData.isCleanedUp.value = true
      cancelAnimationFrame(frame)
      visibility.disconnect()
      observer.disconnect()
      parser.dispose()
      document.removeEventListener('visibilitychange', sceneData.handleVisibilityChange)
      controls.removeEventListener('change', move)
      controls.dispose()
      refs.fadeManager.current.dispose()
      refs.scene.current = null
      refs.shaderMaterials.current = []
      for (const key of GLOBE_LAYER_KEYS) {
        refs.frontLineLayers.current[key] = []
        refs.backLineLayers.current[key] = []
      }
      scene.traverse(obj => {
        if (obj instanceof THREE.Mesh || obj instanceof THREE.Sprite || obj instanceof THREE.Line || obj instanceof THREE.Points) {
          obj.geometry.dispose()
          for (const mat of Array.isArray(obj.material) ? obj.material : [obj.material]) {
            mat.map?.dispose()
            mat.dispose()
          }
        }
      })
      renderer.dispose()
      canvas.remove()
    },
  }
}

export default function RadarMap(props: RadarMapProps) {
  const latest = useRef(props)
  latest.current = props
  const refs = useGlobeRefs()
  const marker = useRef<HTMLDivElement>(null)
  const instance = useRef<ReturnType<typeof mountGlobe> | null>(null)
  const [unavailable, setUnavailable] = useState(false)
  const [sceneReady, setSceneReady] = useState(false)
  const { texturesReady } = useTextureLoading({
    refs, sceneReady, satelliteRequested: false, onSatelliteFailed: noop,
    onStartError: () => setUnavailable(true),
  })
  useEffect(() => {
    if (unavailable || !refs.container.current || !marker.current) return
    try {
      instance.current = mountGlobe(refs.container.current, marker.current, refs, latest,
        () => setUnavailable(true), () => setSceneReady(true))
    } catch (error) {
      console.error('[Radar globe]', error)
      setUnavailable(true)
    }
    return () => {
      instance.current?.dispose()
      instance.current = null
    }
  }, [unavailable])
  useEffect(() => { instance.current?.update(props.items) }, [props.items])
  useEffect(() => { instance.current?.invalidate() }, [props.scan, props.highlightId, props.selectedId, texturesReady])
  return (
    <div className="radar-earth">
      <div className="radar-earth-surface" ref={refs.container} />
      <div className="radar-earth-marker" ref={marker} hidden><span /></div>
      {unavailable && <p className="radar-map-unavailable" role="status">Globe unavailable. Explore the results in the list.</p>}
    </div>
  )
}
