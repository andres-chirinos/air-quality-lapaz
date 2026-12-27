import { defineConfig } from 'astro/config';

const rawBase = process.env.BASE_PATH || '/air-quality-lapaz/';
const trimmed = rawBase.replace(/^\/+|\/+$/g, '');
const normalizedBase = trimmed ? `/${trimmed}/` : '/';

export default defineConfig({
  output: 'static',
  trailingSlash: 'always',
  site: process.env.SITE_URL || 'https://www.andreschirinos.com',
  base: normalizedBase,
  build: {
    inlineStylesheets: 'auto',
  },
});
