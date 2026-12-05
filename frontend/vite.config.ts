import { resolve } from 'node:path';
import { defineConfig } from 'vite';

export default defineConfig({
  // GitHub Pages ではリポジトリ名のサブパス (/itl-news-curator/) で配信するため、パスを相対にする
  base: './',
  build: {
    rollupOptions: {
      input: {
        // スマホ・PC向けの一覧 (入口) と、サイネージ用のスライドショー
        index: resolve(__dirname, 'index.html'),
        signage: resolve(__dirname, 'signage.html'),
      },
    },
  },
});
