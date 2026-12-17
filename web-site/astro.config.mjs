// @ts-check
import { defineConfig } from 'astro/config';

import tailwindcss from '@tailwindcss/vite';

import mdx from '@astrojs/mdx';

// https://astro.build/config
export default defineConfig({
  base: process.env.DOCS_BASE || '/',
  vite: {
    plugins: [tailwindcss()]
  },

  integrations: [mdx()]
});