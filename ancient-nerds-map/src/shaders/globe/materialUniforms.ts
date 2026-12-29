import type * as THREE from 'three'

/** Line and empire materials share these updates. Each shader declares only the uniforms it uses. */
export function updateCameraUniforms(
  materials: THREE.ShaderMaterial[],
  cameraPosition: THREE.Vector3,
  cameraDistance: number,
  hideBackside: number = 0
): void {
  materials.forEach(mat => {
    if (mat.uniforms.uCameraPos) mat.uniforms.uCameraPos.value.copy(cameraPosition)
    if (mat.uniforms.uCameraDist) mat.uniforms.uCameraDist.value = cameraDistance
    if (mat.uniforms.uHideBackside) mat.uniforms.uHideBackside.value = hideBackside
  })
}

export function updateSunDirection(materials: THREE.ShaderMaterial[], sunDirection: THREE.Vector3): void {
  materials.forEach(mat => {
    if (mat.uniforms.uSunDirection) mat.uniforms.uSunDirection.value.copy(sunDirection)
  })
}

export function updateSatelliteMode(materials: THREE.ShaderMaterial[], enabled: boolean): void {
  materials.forEach(mat => {
    if (mat.uniforms.uSatelliteEnabled) mat.uniforms.uSatelliteEnabled.value = enabled
  })
}

export function updateOpacity(material: THREE.ShaderMaterial, opacity: number): void {
  if (material.uniforms.uOpacity) material.uniforms.uOpacity.value = opacity
}
