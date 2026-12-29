import { runInNewContext } from 'node:vm'
import { expect, it, vi } from 'vitest'

import { SW_UPDATE_ONLY } from '../serviceWorkerSnippet'

it('handles a refused update in the same promise chain as the registration lookup', async () => {
  // A rejecting thenable lets the test observe whether the snippet actually
  // subscribes to the update result without leaking a rejection on failure.
  const then = vi.fn((_resolve, reject) => reject(new TypeError('update failed')))
  const update = vi.fn(() => ({ then }))
  const getRegistration = async () => ({ update })
  runInNewContext(SW_UPDATE_ONLY, {
    navigator: { serviceWorker: { getRegistration } },
    addEventListener: (_event: string, onLoad: () => void) => onLoad(),
  })
  await new Promise(resolve => setImmediate(resolve))
  expect(update).toHaveBeenCalledOnce()
  expect(then).toHaveBeenCalledOnce()
})
