const esbuild = require('esbuild');

const watch = process.argv.includes('--watch');

const ctx = esbuild.buildSync({
  entryPoints: ['src/extension.ts'],
  bundle: true,
  platform: 'node',
  target: 'node18',
  format: 'cjs',
  outfile: 'out/extension.js',
  external: ['vscode'],
  sourcemap: true,
  logLevel: 'info',
});

if (!watch) {
  console.log('Build complete.');
}
