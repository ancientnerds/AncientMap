import type * as THREE from 'three'

/** Detach each label before releasing geometry, optional texture and material in that order. */
export function disposeSceneLabels(scene: THREE.Scene, labels: readonly { mesh: THREE.Mesh }[]): void {
  labels.forEach(({ mesh }) => {
    scene.remove(mesh)
    if (mesh.geometry) mesh.geometry.dispose()
    if (mesh.material) {
      const mat = mesh.material as THREE.ShaderMaterial
      if (mat.uniforms?.map?.value) mat.uniforms.map.value.dispose()
      mat.dispose()
    }
  })
}
