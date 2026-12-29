import { expect, it } from 'vitest'
import * as THREE from 'three'
import {
  createBackLineMaterial, createEmpireFillMaterial, createFrontLineMaterial, createStencilMaterial,
  updateEmpireMaterialUniforms, updateEmpireOpacity, updateEmpireSatelliteMode, updateEmpireSunDirection,
  updateLineMaterialUniforms, updateLineOpacity, updateLineSatelliteMode, updateLineSunDirection,
} from '../index'

it.each([
  {
    name: 'line', camera: updateLineMaterialUniforms, sun: updateLineSunDirection,
    satellite: updateLineSatelliteMode, opacity: updateLineOpacity,
  },
  {
    name: 'empire', camera: updateEmpireMaterialUniforms, sun: updateEmpireSunDirection,
    satellite: updateEmpireSatelliteMode, opacity: updateEmpireOpacity,
  },
])('updates $name materials in place and leaves unsupported uniforms absent', ({ camera, sun, satellite, opacity }) => {
  const front = createFrontLineMaterial(0xffffff)
  const fill = createEmpireFillMaterial(0x000000)
  const back = createBackLineMaterial(0xffffff)
  const stencil = createStencilMaterial()
  const empty = new THREE.ShaderMaterial()
  const materials = [front, fill, back, stencil, empty]
  const eye = new THREE.Vector3(5, 6, 7)
  const direction = new THREE.Vector3(1, -2, 3)
  const cameraTarget = front.uniforms.uCameraPos.value
  const sunTarget = fill.uniforms.uSunDirection.value
  camera(materials, eye, 3, 0.6)
  sun(materials, direction)
  satellite(materials, true)
  opacity(fill, 0)
  opacity(empty, 0.7)
  expect(front.uniforms.uCameraPos.value).toBe(cameraTarget)
  expect(cameraTarget).toEqual(eye)
  expect(fill.uniforms.uSunDirection.value).toBe(sunTarget)
  expect(sunTarget).toEqual(direction)
  expect(fill.uniforms.uOpacity.value).toBe(0)
  expect(front.uniforms.uOpacity.value).toBe(1)
  expect(back.uniforms.uHideBackside.value).toBe(0.6)
  expect(stencil.uniforms.uCameraDist.value).toBe(3)
  expect(stencil.uniforms.uSatelliteEnabled.value).toBe(true)
  expect(back.uniforms.uSatelliteEnabled).toBeUndefined()
  expect(stencil.uniforms.uSunDirection).toBeUndefined()
  expect(empty.uniforms).toEqual({})
  camera(materials, eye, 2)
  satellite(materials, false)
  expect(front.uniforms.uHideBackside.value).toBe(0)
  expect(fill.uniforms.uSatelliteEnabled.value).toBe(false)
})
