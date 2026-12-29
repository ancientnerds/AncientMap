import { SESHAT_MAPPINGS } from '../../config/seshatMapping'

/** The globe empire behind a Seshat polity, or undefined where the globe has none.
 *  Lyra's answers name polities, the empire popup opens by globe ID. */
export function globeEmpireId(polityId: string): string | undefined {
  return SESHAT_MAPPINGS.find(m =>
    m.seshatId === polityId || m.periodMappings?.some(p => p.seshatId === polityId))?.empireId
}
