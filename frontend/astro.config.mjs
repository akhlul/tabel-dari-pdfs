// @ts-check
import { cpSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'astro/config';
import tailwindcss from '@tailwindcss/vite';

const API = process.env.API_URL ?? 'http://127.0.0.1:14433';

/** pdf.js loads these at run time from a URL (lib/viewer.ts PDFJS_ASSETS): the image decoders (JBIG2 for
 *  the scanned BPS books, OpenJPEG), the 14 standard fonts, CMaps for CJK fonts and colour profiles.
 *  They are copied into public/pdfjs/ (git-ignored) so dev and build serve them at /pdfjs/. */
function copyPdfjsAssets() {
  return {
    name: 'copy-pdfjs-assets',
    hooks: {
      'astro:config:setup': () => {
        for (const folder of ['wasm', 'standard_fonts', 'cmaps', 'iccs']) {
          cpSync(fileURLToPath(new URL(`./node_modules/pdfjs-dist/${folder}`, import.meta.url)),
            fileURLToPath(new URL(`./public/pdfjs/${folder}`, import.meta.url)), { recursive: true });
        }
      },
    },
  };
}

// Static build; FastAPI serves dist/ in production. In dev, /api is proxied to FastAPI.
export default defineConfig({
  output: 'static',
  build: { format: 'file' },
  server: { port: 4321 },
  devToolbar: { enabled: false },
  integrations: [copyPdfjsAssets()],
  vite: {
    plugins: [tailwindcss()],
    server: { proxy: { '/api': { target: API, changeOrigin: true } } },
    optimizeDeps: { exclude: ['pdfjs-dist'] },
  },
});
