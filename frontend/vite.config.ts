import { defineConfig } from 'vite';

// GitHub Pages ではリポジトリ名のサブパス (/itl-news-curator/) で配信するため、パスを相対にする
export default defineConfig({
  base: './',
});
