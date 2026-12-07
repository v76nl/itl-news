import { resolve } from 'node:path';
import { defineConfig } from 'vite';

export default defineConfig({
  // GitHub Pages ではリポジトリ名のサブパス (/itl-news/) で配信するため、パスを相対にする
  base: './',
  build: {
    // 対象に Safari 18 より古い版を含めると、CSS の圧縮 (Lightning CSS) が backdrop-filter を -webkit- 付きだけに書き換え、
    // それを読まない Edge や Chrome ですりガラスのぼかしが消える。iOS 17 以前ではぼかしなしの半透明のパネルになる
    cssTarget: ['chrome120', 'edge120', 'firefox120', 'safari18'],
    rollupOptions: {
      input: {
        // スマホ・PC向けの一覧 (入口) と、サイネージ用のスライドショー
        index: resolve(__dirname, 'index.html'),
        signage: resolve(__dirname, 'signage.html'),
      },
    },
  },
});
