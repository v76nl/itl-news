# Logo Proposals (`C-03` ベース採用候補)

`iTL News` 向けに採用した `C-03` (`i` の縦棒を `N` の左脚として共有する合字) ベースのロゴ案 8 パターン × 3 バリエーション (`light` / `jw` / `dark`) と、一覧画像を格納しています。

## 一覧画像

![Adopted Logo Candidates (8 Variations x 3 Themes)](antigravity-adopted-8.png)

## カラーパレット

| 名称           | HEX       | 用途                         |
| :------------- | :-------- | :--------------------------- |
| chuo red       | `#E83421` | アクセント・`i` ドット・斜線 |
| integral black | `#000000` | ベース図形・文字骨格         |
| journal white  | `#E9E5E2` | 背景面・反転文字             |

## 採用候補一覧 (`svg/` / `png/`)

各案に `-light` (白地)・`-jw` (Journal White 地)・`-dark` (黒地) の 3 バリエーションを用意しています。

| ID      | ファイル名                               | 特徴                                                                   |
| :------ | :--------------------------------------- | :--------------------------------------------------------------------- |
| `C3-01` | `c3-01-base-{light,jw,dark}`             | 黒の縦2本を赤ドット＋赤斜線で結んだ基本バランス                        |
| `C3-02` | `c3-02-bevel-cut-{light,jw,dark}`        | `i` のドットへ公式 `iTL` パーツと同じ斜め切断面を融合                  |
| `C3-04` | `c3-04-floating-stencil-{light,jw,dark}` | 左・中央・右の3パーツが隙間を保って浮遊するステンシル構造              |
| `C3-12` | `c3-12-aligned-stencil-{light,jw,dark}`  | `C3-04` の赤丸を左縦棒と斜線の両方の延長線上 (中心線・接線一致) へ整列 |
| `C3-06` | `c3-06-circle-seal-{light,jw,dark}`      | アバターや円形バッジ向けの正円エンブレム (3色リング付き)               |
| `C3-09` | `c3-09-soft-corner-{light,jw,dark}`      | 公式パーツと同等の微小角丸＋四角い赤ドット版                           |
| `C3-10` | `c3-10-favicon-bold-{light,jw,dark}`     | ブラウザタブ (`16px` / `24px`) でも潰れない極太バランス                |
| `C3-11` | `c3-11-glass-ui-{light,jw,dark}`         | 本アプリのすりガラス UI を SVG フィルターで再現 (Light / JW / Dark)    |

## Claude Code で作った案 (`cc-`)

同じ `i` と `N` の合字をもとに、Claude Code で作った案です。どの案も白地 (`-light`) と黒地 (`-dark`) の色違いがあります。黒地では、黒の部分を journal white に置き換えます。8案の一覧画像は `claude-adopted-8.png` です。

![Claude Code の8案 (白地・黒地)](claude-adopted-8.png)

| ID     | ファイル名           | 特徴                                                                          |
| :----- | :------------------- | :---------------------------------------------------------------------------- |
| `8-2`  | `cc-8-02-light/dark` | 一覧画面の右上と同じ赤い円を、`i` の点にする                                  |
| `8-9`  | `cc-8-09-light/dark` | 1本の紙の帯を2回折って `N` にする。斜めの部分は紙の裏で、灰色                 |
| `8-10` | `cc-8-10-light/dark` | 8-9 の紙の裏を赤にする                                                        |
| `8-12` | `cc-8-12-light/dark` | 1色の帯と縦棒を3つの四角形で組み、折り目をすき間で見せる                      |
| `8-13` | `cc-8-13-light/dark` | 8-12 の縦棒の端を斜めに切り、角を少し丸める (公式ロゴのパーツの雰囲気)        |
| `8-15` | `cc-8-15-light/dark` | 端を斜めに切った `N` で、斜めの棒を左右の縦棒の奥に回す。すき間で前後を見せる |
| `8-16` | `cc-8-16-light/dark` | 8-15 の奥の斜めを灰色にし、奥行きを強める                                     |
| `8-17` | `cc-8-17-light/dark` | 8-15 の奥の斜めを、点と同じ赤にする                                           |

パーツを借りる案 (8-13・8-15〜8-17) は、学部の公式ロゴの見た目に近い。学部の「ロゴ」・「キービジュアル」ガイドラインは公式ロゴを資料で使うときの決まりで、パーツの形を借りた別のマークについては書かれていない。学部の公式のサービスと思われないよう、公開して使う前に学部の事務に確かめる。

### 作り直し方

`sources/claude-adopted-8.html` が一覧画像の元です。ブラウザで開くとそのまま見られます (書体は Google Fonts の Inter と Noto Sans JP)。`playwright-core` と Chromium のある環境で、次のように PNG・SVG に書き出します。

```sh
node sources/shot.mjs <claude-adopted-8.html の絶対パス> <出力先.png>
# 各案の SVG と 512px の PNG を書き出す
node sources/export.mjs <claude-adopted-8.html の絶対パス> <出力先フォルダ>
```

## フォルダ構成

```text
logo-proposals/
├── README.md
├── antigravity-adopted-8.html        # antigravity-adopted-8.png・c3-* 素材生成元のHTML
├── antigravity-adopted-8.png         # 採用8案×3色の一覧画像 (c3-)
├── claude-adopted-8.png              # Claude Code の8案の一覧画像 (cc-)
├── svg/                              # 編集・拡大可能なベクターSVG素材 (c3- の8案×3色、cc- の8案×白地・黒地)
├── png/                              # 512x512 PNG書き出し素材 (同上)
└── sources/                          # claude-adopted-8.png の元 (HTML) と、PNG・SVG に書き出すスクリプト
```
