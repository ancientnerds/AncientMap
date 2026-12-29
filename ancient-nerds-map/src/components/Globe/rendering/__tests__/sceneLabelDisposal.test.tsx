// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import * as THREE from 'three'
import { expect, it, vi } from 'vitest'
import { useGeoLabels } from '../../../../hooks/globe/useGeoLabels'
import { useLabelVisibility } from '../../../../hooks/globe/useLabelVisibility'
import { FadeManager } from '../../../../utils/FadeManager'
import type { GlobeLabelMesh } from '../../../../utils/LabelRenderer'
import { handleLabelReload, type GeoLabelContext, type GlobeLabel } from '../geoLabelSystem'

vi.mock('../../../../services/OfflineFetch', () => ({
  offlineFetch: vi.fn(async () => Response.json({ labels: [] })),
}))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

function label(scene: THREE.Scene, events: string[], name: string, textured: boolean): GlobeLabel {
  const texture = textured ? new THREE.Texture() : null
  const material = new THREE.ShaderMaterial({ uniforms: { map: { value: texture } } })
  const geometry = new THREE.BufferGeometry()
  const mesh = new THREE.Mesh(geometry, material) as unknown as GlobeLabelMesh
  scene.add(mesh)
  mesh.addEventListener('removed', () => events.push(name + ':removed'))
  geometry.addEventListener('dispose', () => events.push(name + ':geometry'))
  texture?.addEventListener('dispose', () => events.push(name + ':texture'))
  material.addEventListener('dispose', () => events.push(name + ':material'))
  return { mesh, label: { name, lat: 1, lng: 2, type: 'country', rank: 1 }, position: mesh.position }
}

const expected = [
  'main:removed', 'main:geometry', 'main:texture', 'main:material',
  'layer:removed', 'layer:geometry', 'layer:material',
]

it('disposes main and layer labels synchronously before scheduling a reload, including undrawn labels', () => {
  const scene = new THREE.Scene()
  const events: string[] = []
  const ctx = {
    sceneRef: { current: { scene } }, needsLabelReloadRef: { current: true },
    geoLabelsRef: { current: [label(scene, events, 'main', true)] },
    layerLabelsRef: { current: { lakes: [label(scene, events, 'layer', false)] } },
    allLabelMeshesRef: { current: [] }, labelVisibilityStateRef: { current: new Map() },
    labelsLoadedRef: { current: true }, labelsLoadingRef: { current: false },
    setLabelsLoaded: () => events.push('reset'), setLabelReloadTrigger: () => events.push('reload'),
  } as unknown as GeoLabelContext
  handleLabelReload(ctx)
  handleLabelReload(ctx)
  expect(events).toEqual([...expected, 'reset', 'reload'])
  expect(scene.children).toEqual([])
  expect(ctx.layerLabelsRef.current.lakes).toEqual([])
})

it('clears only the requested layer and preserves disposal order on hook recovery', async () => {
  const root = createRoot(document.createElement('div'))
  const scene = new THREE.Scene()
  const events: string[] = []
  let state!: ReturnType<typeof useGeoLabels>
  function Labels() {
    const { labelTypesVisible } = useLabelVisibility()
    state = useGeoLabels({
      scene, labelTypesVisible, geoLabelsVisible: false, zoom: 0, kmPerPixel: 1,
      showEmpireLabels: false, visibleEmpires: new Set(), empireLabelsRef: { current: {} },
      ancientCitiesRef: { current: {} }, ancientCitiesDataRef: { current: {} }, fadeManager: new FadeManager(),
      vectorLayers: {
        coastlines: false, countryBorders: false, rivers: false, lakes: false,
        plateBoundaries: false, glaciers: false, coralReefs: false,
      },
    })
    return null
  }
  try {
    await act(async () => root.render(<Labels />))
    state.geoLabelsRef.current = [label(scene, events, 'main', true)]
    state.layerLabelsRef.current.lakes = [label(scene, events, 'layer', false)]
    state.layerLabelsRef.current.rivers = [label(scene, events, 'river', true)]
    state.clearLayerLabels('rivers')
    state.clearLayerLabels('rivers')
    expect(events).toEqual(['river:removed', 'river:geometry', 'river:texture', 'river:material'])
    expect(scene.children).toHaveLength(2)
    events.length = 0
    await act(async () => { window.dispatchEvent(new Event('webgl-labels-need-reload')) })
    expect(events).toEqual(expected)
    expect(scene.children).toEqual([])
  } finally {
    act(() => root.unmount())
  }
})
