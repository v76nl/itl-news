import { loadDefaultJapaneseParser } from 'budoux';

const jaPhraseParser = loadDefaultJapaneseParser();

// 始め括弧は後続の語句へ、閉じ括弧・句読点は直前の語句へ結合して、行頭・行末の禁則を保つ
const OPENING_BRACKETS = /^[（「『【〔〈《]+$/;
const CLOSING_PUNCT = /^[、。,.!?！？）」』】〕〉》・：；％%℃]+$/;
const WHITESPACE = /^\s+$/;
const JA_CHAR = /^[ぁ-ゖァ-ヺー一-鿿㐀-䶿豈-﫿]$/;
const LATIN_DIGIT_CHAR = /^[A-Za-z0-9]$/;

// これより長い文節は1行からはみ出すおそれがあるため、辞書の単語単位に細かく分ける
const MAX_UNSPLIT_PHRASE_CHARS = 14;

// 1文字ずつ表示するアニメーションの間隔。タイトル全体がおよそ TOTAL_REVEAL_MS で出そろうように、文字数から決める
const TOTAL_REVEAL_MS = 780;
const MIN_CHAR_STEP_MS = 12;
const MAX_CHAR_STEP_MS = 28;

// 和文と欧文・数字の間に入れるアキ (CSS の text-autospace に相当)
const JA_LATIN_AUTOSPACE_EM = 0.1;
// これより小さい補正は見た目に影響しないため、余白を付けない
const MIN_KERN_PX = 0.05;
// 前の文字と縦位置がこの割合以上ずれていたら、別の行とみなす
const SAME_LINE_TOLERANCE = 0.6;

function segmentHeadlineTokens(headline: string): string[] {
  const rawPhrases = jaPhraseParser.parse(headline);
  const wordSegmenter =
    typeof Intl !== 'undefined' && 'Segmenter' in Intl
      ? new Intl.Segmenter('ja', { granularity: 'word' })
      : null;

  const tokens: string[] = [];
  for (const phrase of rawPhrases) {
    for (const part of phrase.split(/(\s+)/)) {
      if (!part) continue;
      if (WHITESPACE.test(part) || Array.from(part).length <= MAX_UNSPLIT_PHRASE_CHARS || !wordSegmenter) {
        tokens.push(part);
        continue;
      }

      const subWords = Array.from(wordSegmenter.segment(part), (s) => s.segment);
      for (let i = 0; i < subWords.length; i++) {
        let w = subWords[i];
        if (OPENING_BRACKETS.test(w) && i + 1 < subWords.length) {
          w += subWords[i + 1];
          i++;
        }
        while (i + 1 < subWords.length && CLOSING_PUNCT.test(subWords[i + 1])) {
          w += subWords[i + 1];
          i++;
        }
        tokens.push(w);
      }
    }
  }
  return tokens;
}

/** 見出しを1文字ずつのspanに分けて描画し、文節の途中で改行しないようにしたうえで字詰めを合わせる。 */
export function renderAnimatedTitle(titleEl: HTMLElement, headline: string) {
  titleEl.setAttribute('aria-label', headline);
  titleEl.innerHTML = '';

  const tokens = segmentHeadlineTokens(headline);
  const visualRoot = document.createElement('span');
  visualRoot.setAttribute('aria-hidden', 'true');

  let charIndex = 0;
  let prevWasSpace = true;
  const charSpans: HTMLElement[] = [];
  const charValues: string[] = [];

  for (let i = 0; i < tokens.length; i++) {
    const token = tokens[i];
    if (WHITESPACE.test(token)) {
      visualRoot.appendChild(document.createTextNode(' '));
      prevWasSpace = true;
      continue;
    }

    let group = token;
    if (OPENING_BRACKETS.test(token) && i + 1 < tokens.length && !WHITESPACE.test(tokens[i + 1])) {
      group += tokens[i + 1];
      i++;
    }
    while (i + 1 < tokens.length && CLOSING_PUNCT.test(tokens[i + 1])) {
      group += tokens[i + 1];
      i++;
    }

    if (!prevWasSpace) {
      visualRoot.appendChild(document.createElement('wbr'));
    }

    const chars = Array.from(group);
    const needsNoWrap = chars.length > 1;
    const container: HTMLElement = needsNoWrap ? document.createElement('span') : visualRoot;
    if (needsNoWrap) {
      container.className = 'title-word';
    }

    for (const ch of chars) {
      const span = document.createElement('span');
      span.className = 'title-char';
      span.style.setProperty('--char-index', String(charIndex++));
      if (prevWasSpace) {
        span.dataset.afterSpace = '1';
      }
      span.textContent = ch;
      container.appendChild(span);
      charSpans.push(span);
      charValues.push(ch);
      prevWasSpace = false;
    }

    if (needsNoWrap) {
      visualRoot.appendChild(container);
    }
  }

  const stepMs = Math.min(MAX_CHAR_STEP_MS, Math.max(MIN_CHAR_STEP_MS, Math.round(TOTAL_REVEAL_MS / Math.max(charIndex, 1))));
  titleEl.style.setProperty('--char-step', `${stepMs}ms`);
  titleEl.appendChild(visualRoot);

  applyTitleKerning(titleEl, charSpans, charValues);
}

/** フォントの読み込み後や画面サイズの変更後に、描画済みの見出しの字詰めを合わせ直す。 */
export function reapplyTitleKerning(titleEl: HTMLElement) {
  const charSpans = Array.from(titleEl.querySelectorAll<HTMLElement>('.title-char'));
  if (charSpans.length === 0) return;

  const charValues = charSpans.map((el) => el.textContent ?? '');
  applyTitleKerning(titleEl, charSpans, charValues);
}

/**
 * 1文字ずつ inline-block にすると palt・kern による字詰めが効かなくなるため、
 * 同じ文字列をプレーンテキストで描いたときの文字位置との差を margin-left で補う。
 */
function applyTitleKerning(titleEl: HTMLElement, charSpans: HTMLElement[], charValues: string[]) {
  if (charSpans.length <= 1) return;

  const computed = getComputedStyle(titleEl);
  const measurer = document.createElement('div');
  measurer.className = 'title-measurer';
  measurer.style.fontFamily = computed.fontFamily;
  measurer.style.fontSize = computed.fontSize;
  measurer.style.fontWeight = computed.fontWeight;
  measurer.style.letterSpacing = computed.letterSpacing;
  measurer.style.fontKerning = computed.fontKerning;
  measurer.style.fontFeatureSettings = computed.fontFeatureSettings;
  const fontSizePx = parseFloat(computed.fontSize) || 0;
  const isAfterSpace = (i: number) => i > 0 && charSpans[i].dataset.afterSpace === '1';

  // プレーンテキスト側で本来の palt + kern 座標を計測
  const textChunks: string[] = [];
  for (let i = 0; i < charValues.length; i++) {
    if (isAfterSpace(i)) {
      textChunks.push(' ');
    }
    textChunks.push(charValues[i]);
  }
  const textNode = document.createTextNode(textChunks.join(''));
  measurer.appendChild(textNode);
  document.body.appendChild(measurer);

  const range = document.createRange();
  const textLefts: number[] = [];
  let utf16Pos = 0;
  for (let i = 0; i < charValues.length; i++) {
    if (isAfterSpace(i)) {
      utf16Pos += 1;
    }
    const ch = charValues[i];
    range.setStart(textNode, utf16Pos);
    range.setEnd(textNode, utf16Pos + ch.length);
    textLefts.push(range.getBoundingClientRect().left);
    utf16Pos += ch.length;
  }

  // inline-block 化した場合の素の文字送りを計測
  measurer.textContent = '';
  const probeSpans: HTMLElement[] = [];
  for (let i = 0; i < charValues.length; i++) {
    if (isAfterSpace(i)) {
      measurer.appendChild(document.createTextNode(' '));
    }
    const probe = document.createElement('span');
    probe.className = 'title-char';
    probe.textContent = charValues[i];
    measurer.appendChild(probe);
    probeSpans.push(probe);
  }

  const spanLefts = probeSpans.map((el) => el.getBoundingClientRect().left);
  measurer.remove();

  for (let i = 1; i < charSpans.length; i++) {
    const target = charSpans[i];
    if (target.dataset.afterSpace === '1') {
      target.dataset.kern = '0';
      target.style.marginLeft = '';
      continue;
    }

    const trueStep = textLefts[i] - textLefts[i - 1];
    const spanStep = spanLefts[i] - spanLefts[i - 1];
    const prevCh = charValues[i - 1];
    const currCh = charValues[i];
    const isJaLatinBoundary =
      (JA_CHAR.test(prevCh) && LATIN_DIGIT_CHAR.test(currCh)) ||
      (LATIN_DIGIT_CHAR.test(prevCh) && JA_CHAR.test(currCh));
    const autospacePx = isJaLatinBoundary ? fontSizePx * JA_LATIN_AUTOSPACE_EM : 0;
    const delta = trueStep - spanStep + autospacePx;

    if (Math.abs(delta) >= MIN_KERN_PX) {
      const rounded = delta.toFixed(2);
      target.dataset.kern = rounded;
      target.style.marginLeft = `${rounded}px`;
    } else {
      target.dataset.kern = '0';
      target.style.marginLeft = '';
    }
  }

  // 折り返し行の先頭では前文字とのカーニング詰めを解除
  for (let i = 1; i < charSpans.length; i++) {
    const target = charSpans[i];
    if (target.dataset.afterSpace === '1' || target.dataset.kern === '0') continue;

    const prev = charSpans[i - 1];
    const sameLine = Math.abs(target.offsetTop - prev.offsetTop) < prev.offsetHeight * SAME_LINE_TOLERANCE;
    if (!sameLine) {
      target.style.marginLeft = '';
    }
  }
}
