import { expect, test } from 'claude-code/testing'

import { checkColors } from '../hooks/make-colors.js'

test('session start sets the Caezen theme once, and it passes checkColors', async ($, on) => {
  // Nothing sits beneath the plugin: each hook here stands for the engine.
  const sets: unknown[] = []

  on('theme.set', (_, e) => {
    sets.push(e)

    return { value: { isDrawn: true, requestId: 'test' } }
  })
  on('session.start', (_, e) => ({ cwd: e.cwd }))

  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })

  expect(sets.length).toBe(1)

  const args = sets[0] as { colors?: unknown }
  const problems = checkColors(args.colors)

  // Contrast notes are fine (the design system's own pairs sit under the bar);
  // anything else is a shape the engine would refuse, such as an unknown key.
  const shape = problems.filter(line => !/\d+\.\d+:1 in (light|dark) mode/.test(line))

  expect(shape).toEqual([])
  expect(problems.some(line => line.startsWith("Desktop won't paint"))).toBe(false)
})
