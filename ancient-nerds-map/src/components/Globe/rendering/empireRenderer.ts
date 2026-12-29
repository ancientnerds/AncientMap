/**
 * empireRenderer.ts - Empire border rendering functions extracted from Globe.tsx
 *
 * All functions that were previously useCallback closures inside Globe.tsx are now
 * standalone functions that take an explicit GlobeRenderContext parameter containing
 * the shared refs and state they need.
 */

import * as THREE from 'three'
import { EMPIRES } from '../../../config/empireData'
import { hasBoundaryYears } from '../../../data/empireBoundaries'
import { LAYER_CONFIG } from '../../../config/vectorLayers'
import { fetchGlobeJson } from '../../../hooks/globe/globeData'
import { pointInGeoJSONGeometry, pointInPolygon } from '../../../utils/geometry'
import { formatYear, formatYearPeriod } from '../../../utils/geoUtils'
import { FadeManager } from '../../../utils/FadeManager'
import {
  createGlobeTangentLabel,
  fadeLabelIn,
  drawUnifiedLabel,
  updateGlobeLabelScale,
  type GlobeLabelMesh,
} from '../../../utils/LabelRenderer'
import {
  createFrontLineMaterial as createFrontMaterial,
  createBackLineMaterial as createBackMaterial,
  createStencilMaterial,
  createEmpireFillMaterial,
} from '../../../shaders/globe'
import { ATLAS_FONT_FAMILY } from '../../../config/globeConstants'

// Alias for backward compatibility (matches Globe.tsx)
const drawLabelWithShadow = drawUnifiedLabel

// =============================================================================
// TYPES
// =============================================================================

/** Scene refs structure matching Globe.tsx sceneRef.current */
export interface GlobeSceneRef {
  renderer: THREE.WebGLRenderer
  scene: THREE.Scene
  camera: THREE.PerspectiveCamera
  controls: any // OrbitControls
  points: THREE.Points | null
  backPoints: THREE.Points | null
  shadowPoints: THREE.Points | null
  globe: THREE.Mesh
}

/**
 * GlobeRenderContext - Contains all the shared refs and state that the empire
 * rendering functions access from Globe.tsx scope. Each function receives this
 * as an explicit parameter instead of closing over component state.
 */
export interface GlobeRenderContext {
  // Core scene ref
  sceneRef: React.MutableRefObject<GlobeSceneRef | null>

  // Shader materials tracking (for camera position updates in animation loop)
  shaderMaterialsRef: React.MutableRefObject<THREE.ShaderMaterial[]>

  // Empire 3D object refs
  empireBorderLinesRef: React.MutableRefObject<Record<string, THREE.Line[]>>
  empireLabelsRef: React.MutableRefObject<Record<string, GlobeLabelMesh>>
  regionLabelsRef: React.MutableRefObject<Record<string, GlobeLabelMesh[]>>
  ancientCitiesRef: React.MutableRefObject<Record<string, GlobeLabelMesh[]>>

  // All label meshes tracking (for scale updates, collision detection)
  allLabelMeshesRef: React.MutableRefObject<GlobeLabelMesh[]>

  // Label visibility state map (for fade in/out management)
  labelVisibilityStateRef: React.MutableRefObject<Map<string, boolean>>

  // Fade manager for animated opacity transitions
  fadeManagerRef: React.MutableRefObject<FadeManager>

  // Data cache refs
  regionDataRef: React.MutableRefObject<Record<string, Array<{ name: string; lat: number; lng: number; years: number[] }>> | null>
  ancientCitiesDataRef: React.MutableRefObject<Record<string, Array<{ name: string; lat: number; lng: number; years: number[]; type: string }>>>
  empirePolygonFeaturesRef: React.MutableRefObject<Record<string, Array<{ geometry: { type: string; coordinates: any } }>>>

  // Abort controllers for cancellation of pending loads
  empireLoadAbortRef: React.MutableRefObject<Record<string, AbortController>>
  pendingBordersRef: React.MutableRefObject<Record<string, PendingBorders>>
  empireYearsRef: React.MutableRefObject<Record<string, number>>
  empireLoadedYearsRef: React.MutableRefObject<Record<string, number>>

  // Visible empires ref (synced from state)
  visibleEmpiresRef: React.MutableRefObject<Set<string>>

  // Satellite mode ref (for back-line visibility)
  satelliteModeRef: React.MutableRefObject<boolean>

  // Callback ref for syncing empire years to parent (called after polygon data loads)
  onEmpireYearsChangeRef: React.MutableRefObject<((years: Record<string, number>) => void) | undefined>

  // Ref to updateGeoLabels function (for re-running collision detection after label creation)
  updateGeoLabelsRef: React.MutableRefObject<(() => void) | null>

  // Debounce timers for label position updates (1s delay)
  empireLabelPositionDebounceRef: React.MutableRefObject<Record<string, NodeJS.Timeout>>

  // Show empire labels ref (synced from state)
  showEmpireLabelsRef: React.MutableRefObject<boolean>

  // Show ancient cities ref (synced from state)
  showAncientCitiesRef: React.MutableRefObject<boolean>

  // kmPerPixel ref (for initial label scale)
  kmPerPixelRef: React.MutableRefObject<number>

  // Empire fill meshes ref (for hover effects)
  empireFillMeshesRef: React.MutableRefObject<Record<string, THREE.Mesh[]>>

  // Raw GeoJSON cache for Mapbox sync
  empireGeoJSONRef: React.MutableRefObject<Record<string, any>>

  // latLngTo3D conversion function
  latLngTo3D: (lat: number, lng: number, r: number) => THREE.Vector3

  // State values needed by some functions (passed as current values, not refs)
  showEmpireLabels: boolean
  showAncientCities: boolean
  empireYearOptions: Record<string, number[]>

  // Callback prop from Globe.tsx for notifying parent about loaded polygon data
  onEmpirePolygonsLoaded?: (empireId: string, year: number, features: any[]) => void

  // State setters needed by loadEmpireBorders
  setLoadingEmpires: (updater: (prev: Set<string>) => Set<string>) => void
  setEmpireYearOptions: (updater: (prev: Record<string, number[]>) => Record<string, number[]>) => void
  setEmpireCentroids: (updater: (prev: Record<string, Record<string, [number, number]>>) => Record<string, Record<string, [number, number]>>) => void
  setEmpireDefaultYears: (updater: (prev: Record<string, number>) => Record<string, number>) => void
  setEmpireYears: (updater: (prev: Record<string, number>) => Record<string, number>) => void
  setLoadedEmpires: (updater: (prev: Set<string>) => Set<string>) => void
  loadedEmpires: Set<string>
}


// =============================================================================
// HELPER FUNCTIONS
// =============================================================================

/**
 * getPolygonFillPositions - Creates fan triangulation from centroid for stencil-based polygon fill.
 * Processes outer ring + holes; stencil XOR handles inside/outside correctly.
 */
export function getPolygonFillPositions(
  coordinates: number[][][],
  radius: number,
  latLngTo3D: (lat: number, lng: number, r: number) => THREE.Vector3
): number[] {
  try {
    const outerRing = coordinates[0]
    if (!outerRing || outerRing.length < 3) {
      console.warn(`[getPolygonFillPositions] Invalid outerRing: ${outerRing ? `length=${outerRing.length}` : 'null/undefined'}`)
      return []
    }

    // Calculate centroid of outer ring
    let centLng = 0, centLat = 0, count = 0
    for (const coord of outerRing) {
      if (Array.isArray(coord) && coord.length >= 2) {
        centLng += coord[0]
        centLat += coord[1]
        count++
      }
    }
    if (count === 0) return []
    centLng /= count
    centLat /= count

    // For concave polygons, the arithmetic centroid may be outside the polygon.
    // Fan triangulation from an external point creates triangles that cross the
    // boundary, producing incorrect XOR stencil results. If centroid is outside,
    // find a point that IS inside by testing midpoints of edges.
    if (!pointInPolygon([centLng, centLat], outerRing)) {
      let found = false
      // Try midpoints of each edge, nudged toward centroid
      for (let i = 0; i < outerRing.length - 1 && !found; i++) {
        const midLng = (outerRing[i][0] + outerRing[i + 1][0]) / 2
        const midLat = (outerRing[i][1] + outerRing[i + 1][1]) / 2
        // Nudge slightly toward centroid to avoid landing exactly on edge
        const testLng = midLng + (centLng - midLng) * 0.1
        const testLat = midLat + (centLat - midLat) * 0.1
        if (pointInPolygon([testLng, testLat], outerRing)) {
          centLng = testLng
          centLat = testLat
          found = true
        }
      }
    }

    const positions: number[] = []
    const centroid3D = latLngTo3D(centLat, centLng, radius)

    // Process all rings (outer + holes) with fan triangulation from centroid
    // The stencil buffer with XOR will correctly handle inside/outside
    const processRing = (ring: number[][]) => {
      const ringPoints: THREE.Vector3[] = []
      for (const coord of ring) {
        if (Array.isArray(coord) && coord.length >= 2) {
          ringPoints.push(latLngTo3D(coord[1], coord[0], radius))
        }
      }
      if (ringPoints.length < 3) return

      // Create fan triangles from centroid to each edge
      for (let i = 0; i < ringPoints.length; i++) {
        const p1 = ringPoints[i]
        const p2 = ringPoints[(i + 1) % ringPoints.length]

        // Triangle: centroid -> p1 -> p2
        positions.push(centroid3D.x, centroid3D.y, centroid3D.z)
        positions.push(p1.x, p1.y, p1.z)
        positions.push(p2.x, p2.y, p2.z)
      }
    }

    // Process outer ring
    processRing(outerRing)

    // Process holes (they will "subtract" via stencil XOR)
    for (let h = 1; h < coordinates.length; h++) {
      const hole = coordinates[h]
      if (Array.isArray(hole) && hole.length >= 3) {
        processRing(hole)
      }
    }

    return positions
  } catch (error) {
    console.warn('Error creating polygon fill:', error)
    return []
  }
}


// =============================================================================
// EMPIRE BORDER FUNCTIONS
// =============================================================================

export interface PendingBorders {
  controller: AbortController
  year?: number
}

function beginBorders(empireId: string, ctx: GlobeRenderContext): PendingBorders {
  const pending = ctx.pendingBordersRef.current
  pending[empireId]?.controller.abort()
  const request = { controller: new AbortController() }
  pending[empireId] = request
  ctx.setLoadingEmpires(prev => new Set(prev).add(empireId))
  return request
}

function finishBorders(empireId: string, ctx: GlobeRenderContext, request: PendingBorders) {
  if (ctx.pendingBordersRef.current[empireId] !== request) return
  delete ctx.pendingBordersRef.current[empireId]
  ctx.setLoadingEmpires(prev => {
    const next = new Set(prev)
    next.delete(empireId)
    return next
  })
}

/** Use the latest available past boundary or the earliest one if the timeline precedes it. */
export function timelineBoundaryYear(years: number[], target: number): number {
  const past = years.filter(year => year <= target)
  return past.length > 0 ? Math.max(...past) : Math.min(...years)
}

/** The years an empire has borders for, also for an empire that is not on the globe. */
export async function loadEmpireMetadata(file: string, signal?: AbortSignal) {
  const metadata = await fetchGlobeJson<{ centroids: Record<string, [number, number]> }>(
    `/data/historical/${file}/metadata.json`, signal,
  )
  if (!hasBoundaryYears(metadata)) {
    throw new Error('Empire metadata has no valid default boundary year')
  }
  return metadata
}

/**
 * loadEmpireBorders - Load empire metadata and default year borders.
 * Fetches metadata.json, then loads default year boundaries, cities, and region labels.
 */
export async function loadEmpireBorders(
  empireId: string,
  ctx: GlobeRenderContext,
  targetYear?: number
): Promise<number | undefined> {
  if (!ctx.sceneRef.current) return undefined
  const empire = EMPIRES.find(e => e.id === empireId)
  if (!empire || ctx.loadedEmpires.has(empireId)) return undefined

  const request = beginBorders(empireId, ctx)
  const { signal } = request.controller

  try {
    // First load metadata to get available years
    const { years, defaultYear, centroids } = await loadEmpireMetadata(empire.file, signal)
    if (signal.aborted || !ctx.sceneRef.current) return

    // Store year options, centroids, and default year
    ctx.setEmpireYearOptions(prev => ({ ...prev, [empireId]: years }))
    ctx.setEmpireCentroids(prev => ({ ...prev, [empireId]: centroids }))
    ctx.setEmpireDefaultYears(prev => ({ ...prev, [empireId]: defaultYear }))

    // If a targetYear is provided (e.g. from global timeline), find the closest available year
    // Otherwise use the default (peak extent) year
    const loadYear = targetYear !== undefined
      ? timelineBoundaryYear(years, targetYear)
      : defaultYear

    // Load the year's boundaries (pass years directly since state hasn't updated yet)
    const loaded = await loadEmpireBordersForYear(empireId, loadYear, empire.color, true, ctx, years, request)
    if (!loaded || signal.aborted) return

    // Load ancient cities for this year
    loadAncientCities(empireId, loadYear, ctx)

    // Load region labels for this year
    loadRegionLabels(empireId, loadYear, ctx)

    return loadYear

  } catch (error) {
    if (!signal.aborted) console.warn(`Failed to load ${empire.name}:`, error)
    return undefined
  } finally {
    finishBorders(empireId, ctx, request)
  }
}

/**
 * removeEmpireFromGlobe - Remove ALL objects tagged with empireId from globe.
 * No cache, just scan and remove. Disposes geometry and materials.
 */
export function removeEmpireFromGlobe(
  empireId: string,
  ctx: GlobeRenderContext
): void {
  ctx.pendingBordersRef.current[empireId]?.controller.abort()
  delete ctx.empireLoadedYearsRef.current[empireId]
  ctx.setEmpireYears(prev => {
    const next = { ...prev }
    delete next[empireId]
    return next
  })
  clearBorderGeometry(empireId, ctx)
}

function clearBorderGeometry(empireId: string, ctx: GlobeRenderContext): void {
  const globe = ctx.sceneRef.current?.globe
  if (!globe) return

  // Scan globe children and collect all objects tagged with this empireId
  const toRemove: THREE.Object3D[] = []
  globe.children.forEach(child => {
    if (child.userData?.empireId === empireId) {
      toRemove.push(child)
    }
  })

  // The stencil and fill meshes share geometry. Border segments share materials.
  const geometries = new Set<THREE.BufferGeometry>()
  const materials = new Set<THREE.Material>()
  toRemove.forEach(obj => {
    globe.remove(obj)
    if (obj instanceof THREE.Mesh || obj instanceof THREE.Line) {
      geometries.add(obj.geometry)
      if (obj.material instanceof THREE.Material) {
        materials.add(obj.material)
      }
    }
  })
  ctx.shaderMaterialsRef.current = ctx.shaderMaterialsRef.current.filter(mat => !materials.has(mat))
  for (const geometry of geometries) geometry.dispose()
  for (const material of materials) material.dispose()
  delete ctx.empireBorderLinesRef.current[empireId]
  delete ctx.empireFillMeshesRef.current[empireId]
  delete ctx.empirePolygonFeaturesRef.current[empireId]
  delete ctx.empireGeoJSONRef.current[empireId]
}

/**
 * loadEmpireBordersForYear - Load empire borders for a specific year.
 * Fetches new data, removes old geometry AFTER new data is ready (prevents flickering),
 * then creates stencil-based fill and border lines.
 */
export async function loadEmpireBordersForYear(
  empireId: string,
  year: number,
  color: number,
  createLabel: boolean = false,
  ctx: GlobeRenderContext,
  yearOptions?: number[],  // Pass year options for initial label creation (before state updates)
  initialRequest?: PendingBorders
): Promise<boolean> {
  if (!ctx.sceneRef.current) return false

  const empire = EMPIRES.find(e => e.id === empireId)
  if (!empire) return false
  const request = initialRequest ?? beginBorders(empireId, ctx)
  request.year = year
  const { signal } = request.controller

  // STEP 1: Fetch the new year's data FIRST (before removing old)
  try {
    const data = await fetchGlobeJson<{
      features: GlobeRenderContext['empirePolygonFeaturesRef']['current'][string]
      properties?: { centroid?: [number, number] }
    }>(`/data/historical/${empire.file}/${year}.geojson`, signal)
    if (signal.aborted || !ctx.sceneRef.current) return false
    if (!Array.isArray(data.features) || !data.features.length) {
      throw new Error('Empire boundaries have no features')
    }

    const { globe } = ctx.sceneRef.current
    // Front material for borders (visible on front side)
    const material = createFrontMaterial(color, 0.9)
    // Back material for borders at 10% opacity (same as coastlines)
    const backMaterial = createBackMaterial(color, 0.9)
    // Each empire gets its own stencil bit so overlapping empires don't cancel each other
    // 8 stencil bits support up to 8 simultaneous empires; wrap around for more
    const empireIdx = EMPIRES.findIndex(e => e.id === empireId)
    const stencilBit = 1 << (empireIdx % 8)
    const stencilMaterial_ = createStencilMaterial(stencilBit)
    const fillMaterial = createEmpireFillMaterial(color, 0.15, stencilBit)

    if (ctx.sceneRef.current) {
      material.uniforms.uCameraPos.value.copy(ctx.sceneRef.current.camera.position)
      backMaterial.uniforms.uCameraPos.value.copy(ctx.sceneRef.current.camera.position)
      stencilMaterial_.uniforms.uCameraPos.value.copy(ctx.sceneRef.current.camera.position)
      fillMaterial.uniforms.uCameraPos.value.copy(ctx.sceneRef.current.camera.position)
    }

    const lines: THREE.Line[] = []
    const radius = LAYER_CONFIG.countryBorders.radius
    const fillRadius = 1.002

    // STEP 2: Deduplicate features - some GeoJSON files have duplicate features with identical coordinates
    // which would cancel out via stencil XOR (feature1 XOR feature2 = 0 if identical)
    const seenGeometries = new Set<string>()
    const uniqueFeatures = data.features.filter((feature: any) => {
      const coordsKey = JSON.stringify(feature.geometry?.coordinates)
      if (seenGeometries.has(coordsKey)) return false
      seenGeometries.add(coordsKey)
      return true
    })

    // STEP 3: Collect fill positions PER POLYGON PART (not merged)
    // Each polygon gets its own stencil+fill mesh pair so fan triangles from
    // different polygons can't interfere via the XOR stencil rule.
    // Within a single polygon, XOR correctly handles holes (inner rings).
    // Deduplicate polygon parts across features (some GeoJSON files repeat them).
    const perPolygonFillPositions: number[][] = []
    const borderPaths: number[][][] = []
    const seenPolygons = new Set<string>()

    uniqueFeatures.forEach((feature: any) => {
      const geomType = feature.geometry?.type
      const coords = feature.geometry?.coordinates
      if (!Array.isArray(coords) || !coords.length) throw new Error('Missing border geometry')

      const processPolygon = (coords: number[][][]) => {
        // Deduplicate polygon parts across features
        const polyKey = JSON.stringify(coords)
        if (seenPolygons.has(polyKey)) return
        seenPolygons.add(polyKey)

        const positions = getPolygonFillPositions(coords, fillRadius, ctx.latLngTo3D)
        if (positions.length > 0) {
          perPolygonFillPositions.push(positions)
        }
      }

      if (geomType === 'Polygon') {
        processPolygon(coords)
        borderPaths.push(...coords)
      } else if (geomType === 'MultiPolygon') {
        coords.forEach((polygon: number[][][]) => {
          processPolygon(polygon)
          borderPaths.push(...polygon)
        })
      } else if (geomType === 'LineString') {
        borderPaths.push(coords)
      } else if (geomType === 'MultiLineString') {
        borderPaths.push(...coords)
      } else {
        throw new Error(`Unsupported empire boundary type: ${geomType}`)
      }
    })
    if (!borderPaths.length || borderPaths.some(path => !Array.isArray(path) || path.length < 2)) {
      throw new Error('Empire boundaries have no usable border path')
    }

    // STEP 4: Remove old geometry AFTER new data is ready (prevents flickering)
    clearBorderGeometry(empireId, ctx)

    // Cache raw GeoJSON for Mapbox sync (after remove, which deletes old cache)
    ctx.empireGeoJSONRef.current[empireId] = data
    ctx.empirePolygonFeaturesRef.current[empireId] = data.features.map((f: any) => ({ geometry: f.geometry }))

    // STEP 5: Create stencil-based fill using two-pass rendering PER POLYGON
    // Each polygon gets its own stencil+fill pair to prevent cross-polygon XOR artifacts
    const empireIndex = EMPIRES.findIndex(e => e.id === empireId)
    const baseRenderOrder = 20 + (empireIndex >= 0 ? empireIndex * 20 : 0)

    if (!ctx.empireFillMeshesRef.current[empireId]) {
      ctx.empireFillMeshesRef.current[empireId] = []
    }

    perPolygonFillPositions.forEach((polyPositions, polyIdx) => {
      const geometry = new THREE.BufferGeometry()
      geometry.setAttribute('position', new THREE.Float32BufferAttribute(polyPositions, 3))
      geometry.computeVertexNormals()

      // Each feature's stencil+fill pair uses consecutive renderOrders
      // Features within the same empire share the same stencil bit but render sequentially
      const polyRenderOrder = baseRenderOrder + polyIdx * 2

      // Pass 1: Stencil write mesh
      const stencilMesh = new THREE.Mesh(geometry, stencilMaterial_)
      stencilMesh.userData.empireId = empireId
      stencilMesh.renderOrder = polyRenderOrder
      globe.add(stencilMesh)

      // Pass 2: Color fill mesh (clears stencil after drawing via ZeroStencilOp)
      const fillMesh = new THREE.Mesh(geometry, fillMaterial)
      fillMesh.userData.empireId = empireId
      fillMesh.userData.isFillMesh = true
      fillMesh.renderOrder = polyRenderOrder + 1
      globe.add(fillMesh)

      ctx.empireFillMeshesRef.current[empireId]!.push(fillMesh)
    })

    if (perPolygonFillPositions.length === 0) {
      console.warn(`[Empire Fill] ${empireId}: No fill positions generated`)
    }

    // STEP 6: Create border lines (use unique features to avoid duplicate borders)
    borderPaths.forEach(coords => {
      const points = coords.map((c: number[]) => ctx.latLngTo3D(c[1], c[0], radius))

      // Front-facing border line
      const line = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(points),
        material
      )
      line.userData.empireId = empireId
      line.renderOrder = 10
      globe.add(line)
      lines.push(line)

      // Back-facing border line (10% opacity like coastlines)
      // renderOrder < 0 ensures it's hidden in satellite mode (see satellite toggle effect)
      const backLine = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(points),
        backMaterial
      )
      backLine.userData.empireId = empireId
      backLine.renderOrder = -5  // Negative = hidden in satellite mode
      backLine.visible = !ctx.satelliteModeRef.current  // Hide immediately if satellite mode active
      globe.add(backLine)
    })

    ctx.empireBorderLinesRef.current[empireId] = lines
    if (lines.length) ctx.shaderMaterialsRef.current.push(material, backMaterial)
    if (perPolygonFillPositions.length) ctx.shaderMaterialsRef.current.push(stencilMaterial_, fillMaterial)

    // Create label (pass yearOptions for initial load before state updates). A change of the year
    // cancels a first load that is still running, so the new year brings the label then.
    if ((createLabel || !ctx.empireLabelsRef.current[empireId]) && data.properties?.centroid) {
      const [lat, lng] = data.properties.centroid
      createEmpireLabel(empireId, empire.name, lat, lng, undefined, undefined, year, ctx, yearOptions)
      // Re-run collision detection to block geo labels near empire labels
      setTimeout(() => ctx.updateGeoLabelsRef.current?.(), 0)
    }

    // Publish only the geometry that actually reached the globe, never another
    // empire's pending slider position. The parent merges this per-empire update.
    ctx.onEmpirePolygonsLoaded?.(empireId, year, data.features)
    ctx.empireLoadedYearsRef.current[empireId] = year
    ctx.onEmpireYearsChangeRef.current?.({ [empireId]: year })
    ctx.setEmpireYears(prev => ({ ...prev, [empireId]: year }))
    ctx.setLoadedEmpires(prev => prev.has(empireId) ? prev : new Set(prev).add(empireId))
    return true
  } catch (error) {
    if (signal.aborted) return false
    console.warn(`Failed to load ${empire.name} year ${year}:`, error)
    const loaded = ctx.empireLoadedYearsRef.current[empireId]
    // The popup already shows the requested year: tell it which one is still drawn.
    if (loaded !== undefined) ctx.onEmpireYearsChangeRef.current?.({ [empireId]: loaded })
    // Revert a failed preview without touching a newer slider position.
    if (ctx.empireYearsRef.current[empireId] === year) {
      ctx.setEmpireYears(prev => {
        if (prev[empireId] !== year) return prev
        const next = { ...prev }
        if (loaded === undefined) delete next[empireId]
        else next[empireId] = loaded
        return next
      })
      if (loaded !== undefined) updateEmpireLabelText(empireId, empire.name, undefined, undefined, loaded, ctx)
    }
    return false
  } finally {
    if (!initialRequest) finishBorders(empireId, ctx, request)
  }
}

/**
 * createEmpireLabel - Create empire name label at centroid with period text.
 * Creates a canvas-based texture with two lines (name + period), positioned on globe surface.
 */
export function createEmpireLabel(
  empireId: string,
  name: string,
  lat: number,
  lng: number,
  startYear: number | undefined,
  endYear: number | undefined,
  currentYear: number | undefined,
  ctx: GlobeRenderContext,
  yearOptions?: number[]
): void {
  if (!ctx.sceneRef.current) return

  // Remove existing label if any
  if (ctx.empireLabelsRef.current[empireId]) {
    ctx.sceneRef.current.scene.remove(ctx.empireLabelsRef.current[empireId])
  }

  // Create canvas for text (two lines: name, current period)
  const canvas = document.createElement('canvas')
  const canvasCtx = canvas.getContext('2d')
  if (!canvasCtx) return

  const fontSize = 57  // 10% bigger
  const periodFontSize = 40  // 40% bigger

  // Use passed yearOptions or fallback to state
  const years = yearOptions || ctx.empireYearOptions[empireId]

  // Calculate period text: (full range) showing current period
  // Use actual available years from metadata instead of config years
  // This ensures we show the actual data range (e.g., 472 instead of 476)
  const actualStartYear = years && years.length > 0 ? years[0] : startYear
  const actualEndYear = years && years.length > 0 ? years[years.length - 1] : endYear
  let periodText = ''
  const fullRange = (actualStartYear !== undefined && actualEndYear !== undefined)
    ? `(${formatYear(actualStartYear)} - ${formatYear(actualEndYear)})`
    : ''
  if (currentYear !== undefined && years) {
    const currentIndex = years.indexOf(currentYear)
    const nextYear = currentIndex < years.length - 1 ? years[currentIndex + 1] : null
    const currentPeriod = formatYearPeriod(currentYear, nextYear)
    periodText = fullRange ? `${fullRange} showing ${currentPeriod}` : `showing ${currentPeriod}`
  } else if (currentYear !== undefined) {
    periodText = fullRange ? `${fullRange} showing ${formatYear(currentYear)}` : `showing ${formatYear(currentYear)}`
  } else {
    periodText = fullRange
  }

  // Measure text widths using same font as drawLabelWithShadow
  canvasCtx.font = `italic 600 ${fontSize}px ${ATLAS_FONT_FAMILY}`
  canvasCtx.letterSpacing = '8px'  // Account for letter spacing in measurement
  const nameMetrics = canvasCtx.measureText(name.toUpperCase())
  canvasCtx.letterSpacing = '0px'
  canvasCtx.font = `italic 400 ${periodFontSize}px ${ATLAS_FONT_FAMILY}`
  const periodMetrics = canvasCtx.measureText(periodText)

  const padding = fontSize * 0.6
  const textWidth = Math.max(nameMetrics.width, periodMetrics.width) + padding * 2
  const textHeight = (periodText ? fontSize * 2.0 : fontSize * 1.5) + padding

  canvas.width = textWidth
  canvas.height = textHeight

  const centerX = textWidth / 2
  const nameY = periodText ? textHeight * 0.35 : textHeight / 2
  const periodY = textHeight * 0.72

  canvasCtx.textAlign = 'center'
  canvasCtx.textBaseline = 'middle'

  // Draw empire name with letter spacing (orange-brown color)
  canvasCtx.letterSpacing = '8px'
  drawLabelWithShadow(canvasCtx, name.toUpperCase(), centerX, nameY, fontSize, '#DAA520', { bold: true, italic: true })  // Goldenrod
  canvasCtx.letterSpacing = '0px'

  // Draw current period (line 2) if available
  if (periodText) {
    drawLabelWithShadow(canvasCtx, periodText, centerX, periodY, periodFontSize, '#BDB76B', { italic: true })  // Dark khaki
  }

  // Create globe-tangent mesh
  const texture = new THREE.CanvasTexture(canvas)
  texture.needsUpdate = true

  // Position on globe surface - empire labels highest (5% above)
  const position = ctx.latLngTo3D(lat, lng, 1.05)

  // Base scale for screen-size calculation - empire labels are large
  const baseScale = 0.06
  const aspect = textWidth / textHeight

  // Create globe-tangent mesh (rotates with globe, faces outward)
  const mesh = createGlobeTangentLabel(texture, position, baseScale, aspect, 1400)  // Higher than geo labels (1000)

  // Set correct scale immediately to prevent one-frame flash at default (1,1,1)
  const kmPerPixel = ctx.kmPerPixelRef.current
  if (kmPerPixel > 0) {
    updateGlobeLabelScale(mesh, kmPerPixel)
  }

  // Start with opacity 0 to prevent flash, then fade in
  const material = mesh.material as THREE.ShaderMaterial
  if (material.uniforms?.opacity) {
    material.uniforms.opacity.value = 0
  }

  ctx.sceneRef.current.scene.add(mesh)
  ctx.empireLabelsRef.current[empireId] = mesh
  ctx.allLabelMeshesRef.current.push(mesh)

  // Initialize visibility state and fade in if toggle is on
  const key = `empire-label-${empireId}`
  ctx.labelVisibilityStateRef.current.set(key, false)  // Start hidden in state
  mesh.visible = false  // Start hidden
  if (ctx.showEmpireLabels) {
    ctx.labelVisibilityStateRef.current.set(key, true)
    fadeLabelIn(mesh, ctx.fadeManagerRef.current, key)
  }
}

/**
 * updateEmpireLabelText - Update empire label text only (without changing position).
 * Used during slider interaction to update the period text without recreating the label.
 */
export function updateEmpireLabelText(
  empireId: string,
  name: string,
  startYear: number | undefined,
  endYear: number | undefined,
  currentYear: number | undefined,
  ctx: GlobeRenderContext,
  yearOptionsParam?: number[]
): void {
  const existingMesh = ctx.empireLabelsRef.current[empireId]
  if (!existingMesh) return

  // Create canvas for text (two lines: name, current period)
  const canvas = document.createElement('canvas')
  const canvasCtx = canvas.getContext('2d')
  if (!canvasCtx) return

  const fontSize = 57  // 10% bigger
  const periodFontSize = 40  // 40% bigger

  // Use passed yearOptions or fall back to state
  const yearOpts = yearOptionsParam || ctx.empireYearOptions[empireId]

  // Calculate period text: (full range) current period
  // Use actual available years from metadata instead of config years
  // This ensures we show the actual data range (e.g., 472 instead of 476)
  const actualStartYear = yearOpts && yearOpts.length > 0 ? yearOpts[0] : startYear
  const actualEndYear = yearOpts && yearOpts.length > 0 ? yearOpts[yearOpts.length - 1] : endYear
  let periodText = ''
  const fullRange = (actualStartYear !== undefined && actualEndYear !== undefined)
    ? `(${formatYear(actualStartYear)} - ${formatYear(actualEndYear)})`
    : ''
  if (currentYear !== undefined) {
    let currentPeriod = ''
    if (yearOpts) {
      const currentIndex = yearOpts.indexOf(currentYear)
      const nextYear = currentIndex < yearOpts.length - 1 ? yearOpts[currentIndex + 1] : null
      currentPeriod = formatYearPeriod(currentYear, nextYear)
    } else {
      currentPeriod = formatYear(currentYear)
    }
    periodText = fullRange ? `${fullRange} showing ${currentPeriod}` : `showing ${currentPeriod}`
  } else {
    periodText = fullRange
  }

  // Measure text widths using same font as drawLabelWithShadow
  canvasCtx.font = `italic 600 ${fontSize}px ${ATLAS_FONT_FAMILY}`
  canvasCtx.letterSpacing = '8px'  // Account for letter spacing in measurement
  const nameMetrics = canvasCtx.measureText(name.toUpperCase())
  canvasCtx.letterSpacing = '0px'
  canvasCtx.font = `italic 400 ${periodFontSize}px ${ATLAS_FONT_FAMILY}`
  const periodMetrics = canvasCtx.measureText(periodText)

  const padding = fontSize * 0.6
  const textWidth = Math.max(nameMetrics.width, periodMetrics.width) + padding * 2
  const textHeight = (periodText ? fontSize * 2.0 : fontSize * 1.5) + padding

  canvas.width = textWidth
  canvas.height = textHeight

  const centerX = textWidth / 2
  const nameY = periodText ? textHeight * 0.35 : textHeight / 2
  const periodY = textHeight * 0.72

  canvasCtx.textAlign = 'center'
  canvasCtx.textBaseline = 'middle'

  // Draw empire name with letter spacing (orange-brown color)
  canvasCtx.letterSpacing = '8px'
  drawLabelWithShadow(canvasCtx, name.toUpperCase(), centerX, nameY, fontSize, '#DAA520', { bold: true, italic: true })  // Goldenrod
  canvasCtx.letterSpacing = '0px'

  // Draw current period (line 2) if available
  if (periodText) {
    drawLabelWithShadow(canvasCtx, periodText, centerX, periodY, periodFontSize, '#BDB76B', { italic: true })  // Dark khaki
  }

  // Update the existing mesh's texture
  const newTexture = new THREE.CanvasTexture(canvas)
  newTexture.needsUpdate = true

  // Dispose old texture and update material (ShaderMaterial uses uniforms.map)
  const material = existingMesh.material as THREE.ShaderMaterial
  if (material.uniforms?.map?.value) {
    material.uniforms.map.value.dispose()
  }
  if (material.uniforms?.map) {
    material.uniforms.map.value = newTexture
  }
  material.needsUpdate = true

  // Update aspect ratio for proper scaling (base scale stays the same)
  existingMesh.userData.aspect = textWidth / textHeight
  // Immediately sync scale to prevent one-frame stretch artifact
  existingMesh.scale.x = existingMesh.scale.y * existingMesh.userData.aspect
}

/**
 * animateEmpireLabelPosition - Animate empire label position smoothly to new location.
 * Uses ease-out cubic for smooth deceleration.
 */
export function animateEmpireLabelPosition(
  empireId: string,
  targetLat: number,
  targetLng: number,
  ctx: GlobeRenderContext,
  duration: number = 500
): void {
  const mesh = ctx.empireLabelsRef.current[empireId]
  if (!mesh) return

  const targetPosition = ctx.latLngTo3D(targetLat, targetLng, 1.05)
  const startPosition = mesh.position.clone()
  const startTime = performance.now()

  const animate = (currentTime: number) => {
    const elapsed = currentTime - startTime
    const progress = Math.min(elapsed / duration, 1)

    // Ease out cubic for smooth deceleration
    const eased = 1 - Math.pow(1 - progress, 3)

    mesh.position.lerpVectors(startPosition, targetPosition, eased)
    // Update orientation to stay tangent to globe
    mesh.lookAt(mesh.position.clone().multiplyScalar(2))

    if (progress < 1) {
      requestAnimationFrame(animate)
    }
  }

  requestAnimationFrame(animate)
}

/**
 * createRegionLabel - Create region label mesh (smaller than empire label, globe-tangent).
 * Returns the mesh without adding it to the scene.
 */
export function createRegionLabel(
  regionName: string,
  lat: number,
  lng: number,
  ctx: GlobeRenderContext
): GlobeLabelMesh {
  const canvas = document.createElement('canvas')
  const canvasCtx = canvas.getContext('2d')!

  const fontSize = 32
  canvasCtx.font = `italic 400 ${fontSize}px ${ATLAS_FONT_FAMILY}`
  const metrics = canvasCtx.measureText(regionName)
  const textWidth = metrics.width + 20
  const textHeight = fontSize * 1.5

  canvas.width = textWidth
  canvas.height = textHeight

  // Draw region name using unified shadow function
  canvasCtx.textAlign = 'center'
  canvasCtx.textBaseline = 'middle'

  const centerX = textWidth / 2
  const centerY = textHeight / 2

  drawLabelWithShadow(canvasCtx, regionName, centerX, centerY, fontSize, '#DEB887', { italic: true })  // Burlywood - bright tan

  const texture = new THREE.CanvasTexture(canvas)
  texture.needsUpdate = true

  // Position on globe surface - region labels below empire (3% above)
  const position = ctx.latLngTo3D(lat, lng, 1.03)

  // Base scale for screen-size calculation - region labels medium size
  const baseScale = 0.02
  const aspect = textWidth / textHeight

  // Create globe-tangent mesh (rotates with globe, faces outward)
  const mesh = createGlobeTangentLabel(texture, position, baseScale, aspect, 998)  // Just below empire labels

  // Start with opacity 0 for fade-in
  const material = mesh.material as THREE.ShaderMaterial
  if (material.uniforms?.opacity) {
    material.uniforms.opacity.value = 0
  }

  return mesh
}

/**
 * loadRegionLabels - Load and display region labels for an empire.
 * Fetches regions.json if not cached, filters regions active in the given year
 * and spatially inside the current empire polygon.
 */
export async function loadRegionLabels(
  empireId: string,
  year: number,
  ctx: GlobeRenderContext
): Promise<void> {
  if (!ctx.sceneRef.current) return

  // Load region data if not cached
  if (!ctx.regionDataRef.current) {
    try {
      ctx.regionDataRef.current = await fetchGlobeJson<GlobeRenderContext['regionDataRef']['current']>('/data/historical/regions.json')
    } catch (error) {
      console.warn('Failed to load region data:', error)
      return
    }
  }

  // The download can complete after the user hid this empire or chose another year.
  if (!ctx.sceneRef.current || ctx.empireLoadedYearsRef.current[empireId] !== year) return
  const regions = ctx.regionDataRef.current?.[empireId]
  if (!regions) return

  // Remove existing region labels for this empire
  if (ctx.regionLabelsRef.current[empireId]) {
    ctx.regionLabelsRef.current[empireId].forEach(mesh => {
      ctx.sceneRef.current?.scene.remove(mesh)
      // Remove from tracking ref
      const idx = ctx.allLabelMeshesRef.current.indexOf(mesh)
      if (idx !== -1) ctx.allLabelMeshesRef.current.splice(idx, 1)
    })
  }

  // Filter regions active in this year
  let activeRegions = regions.filter(region => {
    const [startYear, endYear] = region.years
    return year >= startYear && year <= endYear
  })

  // Filter regions that are spatially inside the current empire polygon
  const polygonFeatures = ctx.empirePolygonFeaturesRef.current[empireId]
  if (polygonFeatures && polygonFeatures.length > 0) {
    activeRegions = activeRegions.filter(region => {
      const coords: [number, number] = [region.lng, region.lat]
      // Check if region center is inside any polygon feature
      for (const feature of polygonFeatures) {
        if (feature.geometry && pointInGeoJSONGeometry(coords, feature.geometry)) {
          return true
        }
      }
      return false
    })
  }

  // Create new region labels
  const meshes: GlobeLabelMesh[] = []
  activeRegions.forEach((region, idx) => {
    const mesh = createRegionLabel(region.name, region.lat, region.lng, ctx)
    mesh.visible = false  // Start hidden
    ctx.sceneRef.current?.scene.add(mesh)
    meshes.push(mesh)
    ctx.allLabelMeshesRef.current.push(mesh)

    // Initialize visibility state and fade in if toggle is on
    const key = `region-${empireId}-${idx}`
    ctx.labelVisibilityStateRef.current.set(key, false)
    if (ctx.showEmpireLabels) {
      ctx.labelVisibilityStateRef.current.set(key, true)
      fadeLabelIn(mesh, ctx.fadeManagerRef.current, key)
    }
  })

  ctx.regionLabelsRef.current[empireId] = meshes
}

/**
 * removeRegionLabels - Remove region labels for an empire.
 * Removes meshes from scene and tracking refs.
 */
export function removeRegionLabels(
  empireId: string,
  ctx: GlobeRenderContext
): void {
  if (!ctx.sceneRef.current) return
  const meshes = ctx.regionLabelsRef.current[empireId]
  if (meshes) {
    meshes.forEach(mesh => {
      ctx.sceneRef.current?.scene.remove(mesh)
      // Remove from tracking ref
      const idx = ctx.allLabelMeshesRef.current.indexOf(mesh)
      if (idx !== -1) ctx.allLabelMeshesRef.current.splice(idx, 1)
    })
    delete ctx.regionLabelsRef.current[empireId]
  }
}

/**
 * createCityMarker - Create city marker mesh (globe-tangent).
 * Returns the mesh without adding it to the scene.
 */
export function createCityMarker(
  cityName: string,
  lat: number,
  lng: number,
  type: 'capital' | 'major',
  ctx: GlobeRenderContext
): GlobeLabelMesh {
  const canvas = document.createElement('canvas')
  const canvasCtx = canvas.getContext('2d')!

  const fontSize = type === 'capital' ? 21 : 22
  const padding = 10

  canvasCtx.font = `400 ${fontSize}px ${ATLAS_FONT_FAMILY}`
  const metrics = canvasCtx.measureText(cityName)
  const textWidth = metrics.width + padding * 2
  const textHeight = fontSize * 1.5

  canvas.width = textWidth
  canvas.height = textHeight

  // Draw city name using unified shadow function (no dot)
  canvasCtx.textAlign = 'center'
  canvasCtx.textBaseline = 'middle'

  const textX = textWidth / 2
  const textY = textHeight / 2
  const textColor = type === 'capital' ? '#F0E68C' : '#DEB887'  // Capitals: khaki/gold, Major cities: burlywood

  drawLabelWithShadow(canvasCtx, cityName, textX, textY, fontSize, textColor)

  const texture = new THREE.CanvasTexture(canvas)
  texture.needsUpdate = true

  // Position on globe surface - cities below regions (1.2% above for capitals, 1% for major)
  const position = ctx.latLngTo3D(lat, lng, type === 'capital' ? 1.012 : 1.01)

  // Base scale for screen-size calculation - city markers small
  const baseScale = type === 'capital' ? 0.027 : 0.028
  const aspect = textWidth / textHeight

  // Create globe-tangent mesh (rotates with globe, faces outward)
  const mesh = createGlobeTangentLabel(texture, position, baseScale, aspect, 999)  // Just below empire labels

  // Start with opacity 0 for fade-in
  const material = mesh.material as THREE.ShaderMaterial
  if (material.uniforms?.opacity) {
    material.uniforms.opacity.value = 0
  }

  return mesh
}

/**
 * loadAncientCities - Load and display ancient cities for an empire.
 * Robust with cancellation support via AbortController.
 * Fetches capitals.json if not cached, filters cities active in the given year
 * and spatially inside the current empire polygon.
 */
export async function loadAncientCities(
  empireId: string,
  year: number,
  ctx: GlobeRenderContext
): Promise<void> {
  if (!ctx.sceneRef.current || !ctx.showAncientCities) return

  // Cancel any pending load for this empire
  if (ctx.empireLoadAbortRef.current[empireId]) {
    ctx.empireLoadAbortRef.current[empireId].abort()
  }

  // Create new AbortController for this load
  const abortController = new AbortController()
  ctx.empireLoadAbortRef.current[empireId] = abortController
  const signal = abortController.signal

  // Helper to check if we should continue
  const shouldContinue = () => {
    if (signal.aborted) return false
    if (!ctx.visibleEmpiresRef.current.has(empireId)) return false
    if (!ctx.sceneRef.current) return false
    return true
  }

  // Remove existing city markers for this empire (synchronous, always safe)
  if (ctx.ancientCitiesRef.current[empireId]) {
    ctx.ancientCitiesRef.current[empireId].forEach(mesh => {
      ctx.sceneRef.current?.scene.remove(mesh)
      const idx = ctx.allLabelMeshesRef.current.indexOf(mesh)
      if (idx !== -1) ctx.allLabelMeshesRef.current.splice(idx, 1)
    })
    delete ctx.ancientCitiesRef.current[empireId]
  }

  // Early exit if cancelled
  if (!shouldContinue()) return

  // Load cities data if not cached
  if (!ctx.ancientCitiesDataRef.current[empireId]) {
    try {
      const allCities = await fetchGlobeJson<typeof ctx.ancientCitiesDataRef.current>('/data/historical/capitals.json', signal)
      if (!shouldContinue()) return
      // Cache all cities data
      Object.keys(allCities).forEach(id => {
        ctx.ancientCitiesDataRef.current[id] = allCities[id]
      })
    } catch (error) {
      if (error instanceof Error && error.name === 'AbortError') return  // Cancelled, not an error
      console.warn('Failed to load ancient cities data:', error)
      return
    }
  }

  // Final check before creating markers
  if (!shouldContinue()) return

  const cities = ctx.ancientCitiesDataRef.current[empireId]
  if (!cities) return

  // Filter cities that existed in the current year
  let activeCities = cities.filter(city => {
    const [startYear, endYear] = city.years
    return year >= startYear && year <= endYear
  })

  // Filter cities that are spatially inside the current empire polygon
  const polygonFeatures = ctx.empirePolygonFeaturesRef.current[empireId]
  if (polygonFeatures && polygonFeatures.length > 0) {
    activeCities = activeCities.filter(city => {
      const coords: [number, number] = [city.lng, city.lat]
      // Check if city is inside any polygon feature
      for (const feature of polygonFeatures) {
        if (feature.geometry && pointInGeoJSONGeometry(coords, feature.geometry)) {
          return true
        }
      }
      return false
    })
  }

  // Create markers for active cities
  const markers: GlobeLabelMesh[] = []
  activeCities.forEach((city, idx) => {
    if (!shouldContinue()) return  // Check during loop too
    const marker = createCityMarker(
      city.name,
      city.lat,
      city.lng,
      city.type as 'capital' | 'major',
      ctx
    )
    marker.visible = false  // Start hidden
    ctx.sceneRef.current?.scene.add(marker)
    markers.push(marker)
    ctx.allLabelMeshesRef.current.push(marker)

    // Initialize visibility state and fade in
    const key = `city-${empireId}-${idx}`
    ctx.labelVisibilityStateRef.current.set(key, true)
    fadeLabelIn(marker, ctx.fadeManagerRef.current, key)
  })

  // Only store if we completed successfully and empire is still visible
  if (shouldContinue() && markers.length > 0) {
    ctx.ancientCitiesRef.current[empireId] = markers
  }

  // Clean up AbortController reference
  if (ctx.empireLoadAbortRef.current[empireId] === abortController) {
    delete ctx.empireLoadAbortRef.current[empireId]
  }
}

/**
 * removeAncientCities - Remove ancient cities for an empire.
 * Aborts pending loads, removes existing markers from scene, idempotent.
 */
export function removeAncientCities(
  empireId: string,
  ctx: GlobeRenderContext
): void {
  // Abort any pending load for this empire first
  if (ctx.empireLoadAbortRef.current[empireId]) {
    ctx.empireLoadAbortRef.current[empireId].abort()
    delete ctx.empireLoadAbortRef.current[empireId]
  }

  // Remove existing markers from scene
  if (ctx.ancientCitiesRef.current[empireId]) {
    ctx.ancientCitiesRef.current[empireId].forEach(mesh => {
      ctx.sceneRef.current?.scene.remove(mesh)
      const idx = ctx.allLabelMeshesRef.current.indexOf(mesh)
      if (idx !== -1) ctx.allLabelMeshesRef.current.splice(idx, 1)
    })
    delete ctx.ancientCitiesRef.current[empireId]
  }
}
