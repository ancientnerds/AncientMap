import type { DailyReward, StarterReward } from '../../types/cards'

/** One line for a claimed daily reward. A streak pack is already opened: its cards are in the collection. */
export function dailyRewardText({ credits, card, daily_streak, streak_reward: bonus }: DailyReward): string {
  const parts = [`+${credits} credits`]
  if (card) parts.push(`Card: ${card.name}`)
  parts.push(`Streak: ${daily_streak} days`)
  if (bonus?.type === 'credits') parts.push(`Streak bonus: +${bonus.value} credits!`)
  if (bonus?.type === 'pack') {
    const pack = bonus.value.charAt(0).toUpperCase() + bonus.value.slice(1)
    parts.push(`Streak bonus: ${pack} Pack opened: ${bonus.cards.map(c => c.name).join(', ')}`)
  }
  return parts.join(' | ')
}

/** The starter claim draws Common and Uncommon cards the player does not own yet, ten at most. */
export function starterRewardText({ count }: StarterReward): string {
  return count === 0
    ? 'No starter cards available: there is no Common or Uncommon card left that you do not own.'
    : `Starter deck claimed: ${count} cards`
}
