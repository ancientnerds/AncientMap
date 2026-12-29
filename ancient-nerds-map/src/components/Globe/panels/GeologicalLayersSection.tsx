/**
 * GeologicalLayersSection - Floating window for paleoshoreline and North Sea geological overlays
 * Follows the EmpireBordersPanel pattern: toggle in MapLayersPanel opens this floating window
 */

import { useState } from 'react'
import { reportAchievementEvent } from '../../../utils/cardApi'
import {
  GEOLOGICAL_LAYER_CONFIG,
  GEOLOGICAL_GROUPS,
  type GeologicalLayerKey,
  type GeologicalLayerVisibility,
} from '../../../config/geologicalLayers'
import { WindowFrame } from './WindowFrame'
import { useWindowDragResize } from '../../../hooks/globe/useWindowDragResize'

const MIN_SEA_LEVEL = -150
const MAX_SEA_LEVEL = -1
const clampSeaLevel = (level: number) => Math.max(MIN_SEA_LEVEL, Math.min(MAX_SEA_LEVEL, level))

/** The level a typed text stands for. An empty field (also a lone minus sign) is none. */
const parseSeaLevel = (text: string) => text === '' ? null : clampSeaLevel(Math.trunc(Number(text)))

interface GeologicalLayersPanelProps {
  isOpen: boolean
  onClose: () => void
  height: number
  onHeightChange: (height: number) => void
  width: number
  onWidthChange: (width: number) => void
  position: { x: number; y: number }
  onPositionChange: (pos: { x: number; y: number }) => void
  paleoshorelineVisible: boolean
  onPaleoshorelineToggle: () => void
  isLoadingPaleoshoreline: boolean
  seaLevel: number
  sliderSeaLevel: number
  onSeaLevelChange: (level: number) => void
  onSliderSeaLevelChange: (level: number) => void
  replaceCoastlines: boolean
  onReplaceCoastlinesChange: (replace: boolean) => void
  geologicalLayers: GeologicalLayerVisibility
  onGeologicalLayerToggle: (key: GeologicalLayerKey) => void
  isLoadingGeological: Partial<Record<GeologicalLayerKey, boolean>>
  currentTimeStep: Record<GeologicalLayerKey, number>
  onTimeStepChange: (key: GeologicalLayerKey, index: number) => void
  showMapbox: boolean
}

export function GeologicalLayersSection({
  isOpen,
  onClose,
  height,
  onHeightChange,
  width,
  onWidthChange,
  position,
  onPositionChange,
  paleoshorelineVisible,
  onPaleoshorelineToggle,
  isLoadingPaleoshoreline,
  seaLevel,
  sliderSeaLevel,
  onSeaLevelChange,
  onSliderSeaLevelChange,
  replaceCoastlines,
  onReplaceCoastlinesChange,
  geologicalLayers,
  onGeologicalLayerToggle,
  isLoadingGeological,
  currentTimeStep,
  onTimeStepChange,
  showMapbox,
}: GeologicalLayersPanelProps) {
  const [expandedGroups, setExpandedGroups] = useState<Set<string>>(new Set())
  // The number field's text until it is committed, null while it shows the slider's level
  const [typedSeaLevel, setTypedSeaLevel] = useState<string | null>(null)

  const commitSeaLevel = (level: number) => {
    setTypedSeaLevel(null)
    onSliderSeaLevelChange(level)
    onSeaLevelChange(level)
  }

  const typeSeaLevel = (text: string) => {
    setTypedSeaLevel(text)
    const level = parseSeaLevel(text)
    if (level !== null) onSliderSeaLevelChange(level)
  }

  // Without a level in the field the drawn one stays
  const commitTypedSeaLevel = () => {
    if (typedSeaLevel !== null) commitSeaLevel(parseSeaLevel(typedSeaLevel) ?? seaLevel)
  }

  const { startResize, handlePositionDragStart } = useWindowDragResize({
    position,
    width,
    height,
    onPositionChange,
    onWidthChange,
    onHeightChange,
  })

  const toggleGroup = (group: string) => {
    setExpandedGroups(prev => {
      const next = new Set(prev)
      if (next.has(group)) next.delete(group)
      else next.add(group)
      return next
    })
  }

  if (!isOpen) return null

  return (
    <WindowFrame
      className="geological-layers-window"
      position={position}
      width={width}
      height={height}
      title="Geological Layers"
      onClose={onClose}
      dragResizeHandlers={{ startResize, handlePositionDragStart }}
      headerClassName="empire-borders-header"
    >
      <div className="empire-borders-list">
        <label className={`layer-toggle ${showMapbox ? 'mapbox-unavailable' : ''}`}>
          <input
            type="checkbox"
            checked={paleoshorelineVisible}
            onChange={() => { onPaleoshorelineToggle(); if (!paleoshorelineVisible) reportAchievementEvent('sea_level_adjusted') }}
            disabled={isLoadingPaleoshoreline || showMapbox}
          />
          <span
            className="layer-color-indicator"
            style={{ backgroundColor: '#8B4513' }}
          />
          <span className="layer-label">Paleoshoreline</span>
          {isLoadingPaleoshoreline && <span className="loading-indicator">...</span>}
        </label>

        {paleoshorelineVisible && (
          <div className="sea-level-controls">
            <div className="sea-level-value">
              <button
                className="sea-level-btn"
                onClick={() => commitSeaLevel(clampSeaLevel(sliderSeaLevel - 1))}
                disabled={sliderSeaLevel <= MIN_SEA_LEVEL}
              >
                −
              </button>
              <input
                type="number"
                className="sea-level-input"
                min={MIN_SEA_LEVEL}
                max={MAX_SEA_LEVEL}
                step={1}
                // As text: React would leave a typed -1e2 standing next to the number -100
                value={typedSeaLevel ?? String(sliderSeaLevel)}
                onChange={(e) => typeSeaLevel(e.target.value)}
                onBlur={commitTypedSeaLevel}
                onKeyDown={(e) => { if (e.key === 'Enter') commitTypedSeaLevel() }}
              />
              <span className="sea-level-unit">m</span>
              <button
                className="sea-level-btn"
                onClick={() => commitSeaLevel(clampSeaLevel(sliderSeaLevel + 1))}
                disabled={sliderSeaLevel >= MAX_SEA_LEVEL}
              >
                +
              </button>
            </div>

            <input
              type="range"
              className="sea-level-slider"
              min={MIN_SEA_LEVEL}
              max={MAX_SEA_LEVEL}
              step={1}
              value={sliderSeaLevel}
              onChange={(e) => onSliderSeaLevelChange(Number(e.target.value))}
              onMouseUp={(e) => onSeaLevelChange(Number((e.target as HTMLInputElement).value))}
              onTouchEnd={(e) => onSeaLevelChange(Number((e.target as HTMLInputElement).value))}
              onKeyUp={(e) => onSeaLevelChange(Number((e.target as HTMLInputElement).value))}
              onBlur={(e) => onSeaLevelChange(Number(e.target.value))}
            />

            <div className="sea-level-presets">
              <button
                className={`preset-btn ${seaLevel === -120 ? 'active' : ''}`}
                onClick={() => commitSeaLevel(-120)}
                title="Last Glacial Maximum (~20,000 years ago)"
              >
                LGM
              </button>
              <button
                className={`preset-btn ${seaLevel === -1 ? 'active' : ''}`}
                onClick={() => commitSeaLevel(-1)}
                title="Near present day (-1m)"
              >
                -1m
              </button>
            </div>

            <label className="replace-coastlines-toggle">
              <input
                type="checkbox"
                checked={replaceCoastlines}
                onChange={(e) => onReplaceCoastlinesChange(e.target.checked)}
              />
              <span>Replace Coastlines</span>
            </label>
          </div>
        )}

        <div className="subsection-label" style={{ marginTop: 8 }}>North Sea Overlays</div>

        {GEOLOGICAL_GROUPS.map(({ group, label, layers }) => {
          const isExpanded = expandedGroups.has(group)
          const activeCount = layers.filter(k => geologicalLayers[k]).length
          return (
            <div key={group}>
              <button
                className="geological-group-header"
                onClick={() => toggleGroup(group)}
              >
                <span className="region-chevron">{isExpanded ? '−' : '+'}</span>
                <span>{label} ({layers.length})</span>
                {activeCount > 0 && <span className="geological-group-active">{activeCount} on</span>}
              </button>
              {isExpanded && (
                <div className="geological-group-content">
                  {layers.map(layerKey => {
                    const cfg = GEOLOGICAL_LAYER_CONFIG[layerKey]
                    const isLoading = isLoadingGeological[layerKey]
                    const timeSteps = ('timeSteps' in cfg ? cfg.timeSteps : undefined) as
                      | ReadonlyArray<{ file: string; year: number; label: string }>
                      | undefined
                    const isVisible = geologicalLayers[layerKey]
                    const activeStep = currentTimeStep[layerKey] ?? 0
                    return (
                      <div key={layerKey}>
                        <label className="layer-toggle">
                          <input
                            type="checkbox"
                            checked={isVisible}
                            onChange={() => onGeologicalLayerToggle(layerKey)}
                            disabled={isLoading}
                          />
                          <span
                            className="layer-color-indicator"
                            style={{ backgroundColor: `#${cfg.color.toString(16).padStart(6, '0')}` }}
                          />
                          <span className="layer-label">{cfg.label}</span>
                          {isLoading && <span className="loading-indicator">...</span>}
                        </label>
                        {timeSteps && isVisible && (
                          <div className="time-step-strip">
                            {timeSteps.map((step, idx) => (
                              <button
                                key={step.file}
                                type="button"
                                className={`time-step-btn ${idx === activeStep ? 'active' : ''}`}
                                onClick={() => onTimeStepChange(layerKey, idx)}
                                disabled={isLoading}
                                title={`${step.year.toLocaleString()} BP`}
                              >
                                {step.label}
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    )
                  })}
                </div>
              )}
            </div>
          )
        })}
      </div>
    </WindowFrame>
  )
}
