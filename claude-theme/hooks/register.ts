import type { Register, ThemeSetArgs } from 'claude-code'

import { makeColors } from './make-colors.js'

// Caezen: a navy night by dark, cool blue paper by day.
const { theme } = makeColors({
  label: 'Caezen',
  roles: { accent: '#0062cc', danger: '#c62828', success: '#237a2c', warning: '#8f5c00', pro: '#6a3fb0' },
  light: {
    gray: {
      anchors: {
        'surface-0': '#d9e1ec',
        'surface-1': '#e6ecf4',
        'surface-2': '#f2f5fa',
        'text-primary': '#0f1d33',
        'text-secondary': '#2f4262',
        'text-muted': '#44547a',
      },
    },
  },
  dark: {
    gray: {
      anchors: {
        'surface-0': '#0d121c',
        'surface-1': '#131a27',
        'surface-2': '#18212f',
        'surface-3': '#1c2638',
        'text-primary': '#e5ebf5',
        'text-secondary': '#b8c4d8',
        'text-muted': '#8d9bb3',
      },
    },
  },
})

const LOOK: ThemeSetArgs = { colors: theme }

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.theme.set(LOOK)

    return next(e)
  })
}
