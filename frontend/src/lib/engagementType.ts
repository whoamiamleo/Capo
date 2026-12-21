import type { EngagementType } from '../api/types'

// Human-readable labels for the stored engagement_type enum. Read-only display of
// the value chosen at creation. Keep in sync with EngagementType in api/types.ts.
const LABELS: Record<EngagementType, string> = {
  web_app: 'Web App',
  mobile_app: 'Mobile App',
  api: 'API',
  external_network: 'External Network',
  internal_network: 'Internal Network',
  cloud: 'Cloud',
  wireless: 'Wireless',
  thick_client: 'Thick Client',
  social_engineering: 'Social Engineering',
  physical: 'Physical',
  red_team: 'Red Team',
}

/** Every engagement type, in picker order. Derived from the label map, so a type
 *  added there (and to EngagementType) is offered without a second list. */
export const ENGAGEMENT_TYPES = Object.keys(LABELS) as EngagementType[]

/** Display label for an engagement type. Falls back to a title-cased form for any
 *  value not in the map (forward-compatible if the backend adds a type). */
export function engagementTypeLabel(type: EngagementType | string): string {
  if (type in LABELS) return LABELS[type as EngagementType]
  return String(type)
    .split('_')
    .map((w) => (w ? w[0].toUpperCase() + w.slice(1) : w))
    .join(' ')
}
