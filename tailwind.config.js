/** @type {import('tailwindcss').Config} */
// Two things changed with Tailwind 4 and are handled here:
//  * The `<alpha-value>` placeholder is gone; a theme colour is a plain colour value and the `/opacity`
//    modifier becomes `color-mix()`. The variables therefore hold complete colours (`#38bdf8`) instead of
//    RGB channels, which is why input.css no longer wraps them in `rgb()`.
//  * `tailwindcss/colors` ships the retuned OKLCH palette (slate-400 is `#90a1b9` instead of `#94a3b8`).
//    The documented design (DESIGN.md, the contrast tests) is built on the 3.x values, so the palette is
//    pinned here. A change of the palette is a design decision, not a side effect of a build-tool bump.
const plugin = require('tailwindcss/plugin');

// Colors are CSS variables, so the theme switch only changes their values (dark is the default, light inverts the scale).
const PALETTES = ['slate', 'sky', 'violet', 'rose', 'amber', 'emerald', 'orange'];
const SHADES = ['50', '100', '200', '300', '400', '500', '600', '700', '800', '900', '950'];
const INVERTED = { 50: 950, 100: 900, 200: 800, 300: 700, 400: 600, 500: 500, 600: 400, 700: 300, 800: 200, 900: 100, 950: 50 };

// The Tailwind 3.4 palette, as emitted by the stylesheet the interface shipped with.
const PALETTE = {
  slate: {
    50: '#f8fafc', 100: '#f1f5f9', 200: '#e2e8f0', 300: '#cbd5e1', 400: '#94a3b8', 500: '#64748b',
    600: '#475569', 700: '#334155', 800: '#1e293b', 900: '#0f172a', 950: '#020617',
  },
  sky: {
    50: '#f0f9ff', 100: '#e0f2fe', 200: '#bae6fd', 300: '#7dd3fc', 400: '#38bdf8', 500: '#0ea5e9',
    600: '#0284c7', 700: '#0369a1', 800: '#075985', 900: '#0c4a6e', 950: '#082f49',
  },
  violet: {
    50: '#f5f3ff', 100: '#ede9fe', 200: '#ddd6fe', 300: '#c4b5fd', 400: '#a78bfa', 500: '#8b5cf6',
    600: '#7c3aed', 700: '#6d28d9', 800: '#5b21b6', 900: '#4c1d95', 950: '#2e1065',
  },
  rose: {
    50: '#fff1f2', 100: '#ffe4e6', 200: '#fecdd3', 300: '#fda4af', 400: '#fb7185', 500: '#f43f5e',
    600: '#e11d48', 700: '#be123c', 800: '#9f1239', 900: '#881337', 950: '#4c0519',
  },
  amber: {
    50: '#fffbeb', 100: '#fef3c7', 200: '#fde68a', 300: '#fcd34d', 400: '#fbbf24', 500: '#f59e0b',
    600: '#d97706', 700: '#b45309', 800: '#92400e', 900: '#78350f', 950: '#451a03',
  },
  emerald: {
    50: '#ecfdf5', 100: '#d1fae5', 200: '#a7f3d0', 300: '#6ee7b7', 400: '#34d399', 500: '#10b981',
    600: '#059669', 700: '#047857', 800: '#065f46', 900: '#064e3b', 950: '#022c22',
  },
  orange: {
    50: '#fff7ed', 100: '#ffedd5', 200: '#fed7aa', 300: '#fdba74', 400: '#fb923c', 500: '#f97316',
    600: '#ea580c', 700: '#c2410c', 800: '#9a3412', 900: '#7c2d12', 950: '#431407',
  },
};

// slate-500 carries the faint text (helper copy, placeholders, meta). Tailwind's own value reaches only 4.2:1 on the dark
// page and 3.8:1 on slate-800 fills, so both themes use a value that gives at least 4.5:1 on the page and on cards.
const FAINT_TEXT = { dark: '#7183a0', light: '#5c6b82' };

const tokens = theme => {
  const vars = {};
  for (const name of PALETTES) {
    for (const shade of SHADES) {
      vars[`--${name}-${shade}`] = PALETTE[name][theme === 'dark' ? shade : INVERTED[shade]];
    }
  }
  vars['--slate-500'] = FAINT_TEXT[theme];
  vars['--white'] = theme === 'dark' ? '#ffffff' : '#0f172a';
  return vars;
};

const themed = name => Object.fromEntries(SHADES.map(shade => [shade, `var(--${name}-${shade})`]));

module.exports = {
  content: ['./chronicle/templates/**/*.html'],
  theme: {
    extend: {
      colors: {
        ...Object.fromEntries(PALETTES.map(name => [name, themed(name)])),
        white: 'var(--white)',
        // Text on the bright accent buttons stays dark in both themes.
        ink: 'rgb(2 6 23)',
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', 'sans-serif'],
        mono: ['JetBrains Mono', 'ui-monospace', 'monospace'],
      },
    },
  },
  plugins: [
    require('@tailwindcss/typography'),
    plugin(({ addBase }) => {
      addBase({
        ':root': { ...tokens('dark'), colorScheme: 'dark' },
        ':root[data-theme="light"]': { ...tokens('light'), colorScheme: 'light' },
        '@media (prefers-color-scheme: light)': {
          ':root:not([data-theme="dark"])': { ...tokens('light'), colorScheme: 'light' },
        },
      });
    }),
  ],
};
