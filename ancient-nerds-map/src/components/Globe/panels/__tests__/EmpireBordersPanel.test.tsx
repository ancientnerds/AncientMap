import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it, vi } from 'vitest'
import { EMPIRES } from '../../../../config/empireData'
import { EmpireBordersPanel } from '../EmpireBordersPanel'

function render(year?: number) {
  const { id, region } = EMPIRES[0]
  return renderToStaticMarkup(
    <EmpireBordersPanel
      isOpen onClose={vi.fn()} height={300} width={400} position={{ x: 0, y: 0 }}
      onHeightChange={vi.fn()} onWidthChange={vi.fn()} onPositionChange={vi.fn()}
      visibleEmpires={new Set([id])} onToggleEmpire={vi.fn()} loadingEmpires={new Set()}
      empireYears={year === undefined ? {} : { [id]: year }}
      empireYearOptions={{ [id]: [-200, 0, 100] }} empireDefaultYears={{ [id]: 100 }}
      onChangeEmpireYear={vi.fn()} onUpdateEmpireYearDisplay={vi.fn()} onEmpireYearSliderInput={vi.fn()}
      expandedRegions={new Set([region])} onToggleRegion={vi.fn()}
      globalTimelineEnabled={false} onToggleGlobalTimeline={vi.fn()}
      globalTimelineYear={0} globalTimelineRange={{ min: -200, max: 100 }}
      onGlobalTimelineYearChange={vi.fn()} onGlobalTimelineYearInput={vi.fn()}
      onSelectAll={vi.fn()} onSelectNone={vi.fn()} onSelectInvert={vi.fn()}
      empireMetadata={new Map([[id, { startYear: -200, endYear: 100, defaultYear: 100 }]])}
    />,
  )
}

it('keeps the selected zero year instead of switching to the first option', () => {
  const markup = render(0)
  expect(markup).toContain('class="empire-year-display">0 AD')
  expect(markup).toMatch(/class="empire-year-slider-inline"[^>]+value="1"/)
})

it('does not present the start of an empire as a successfully loaded date', () => {
  expect(render()).not.toContain('class="empire-year-display">200 BC')
})
