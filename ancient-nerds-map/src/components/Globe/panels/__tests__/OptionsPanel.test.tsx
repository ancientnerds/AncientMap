import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it, vi } from 'vitest'
import { OptionsPanel } from '../OptionsPanel'

it.each([
  { ok: 0, error: 0, unknown: 2, unavailable: 1, expected: 'unknown' },
  { ok: 0, error: 2, unknown: 0, unavailable: 1, expected: 'error' },
  { ok: 0, error: 0, unknown: 0, unavailable: 3, expected: 'unknown' },
  { ok: 1, error: 1, unknown: 0, unavailable: 1, expected: 'warning' },
  { ok: 2, error: 0, unknown: 0, unavailable: 1, expected: 'connected' },
])('shows $expected for $ok healthy, $error failed, $unknown unknown and $unavailable unavailable connectors',
  ({ expected, ...counts }) => {
    const markup = renderToStaticMarkup(
      <OptionsPanel
        showTooltips onToggleTooltips={vi.fn()} showCoordinates onToggleCoordinates={vi.fn()}
        showScale onToggleScale={vi.fn()} hudScale={1} hudScalePreview={null}
        onHudScaleChange={vi.fn()} onHudScalePreviewChange={vi.fn()}
        dotSize={6} onDotSizeChange={vi.fn()} onHideHud={vi.fn()} onScreenshot={vi.fn()}
        sceneReady backgroundLoadingComplete labelsLoaded dataSourceIndicator=""
        gpuName={null} lowFps={false} lowFpsReady={false}
        connectorsStatus={{ total: 3, warning: 0, ...counts }} onConnectorsClick={vi.fn()}
      />,
    )
    expect(markup).toContain(`class="connectors-led ${expected}"`)
  },
)
