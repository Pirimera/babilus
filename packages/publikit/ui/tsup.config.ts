import { defineConfig } from 'tsup';

export default defineConfig({
  entry: ['src/index.ts'],
  format: ['esm', 'cjs'],
  dts: {
    compilerOptions: {
      ignoreDeprecations: '6.0',
    },
  },
  sourcemap: true,
  clean: true,
  treeshake: true,
  splitting: false,
  minify: false,
  // Peer deps: use consumer's versions to avoid duplicates and React conflicts
  external: [
    '@publikit/hooks',
    '@publikit/utils',
    'react',
    'react-dom',
    'react/jsx-runtime',
    'lucide-react',
    'tailwindcss',
    'recharts',
  ],
  esbuildOptions(options) {
    options.jsx = 'automatic';
  },
});
