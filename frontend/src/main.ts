import './style.css';
import { loadDefaultJapaneseParser } from 'budoux';
import QRCode from 'qrcode';

const jaPhraseParser = loadDefaultJapaneseParser();

interface Article {
  title: string;
  url: string;
  pub_date: string;
  reason: string;
}

interface ParsedTitle {
  headline: string;
  source: string;
}

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

const EMPTY_ICON = `
  <svg class="state-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true">
    <rect x="3" y="4" width="18" height="16"></rect>
    <path d="M7 9h10M7 13h6"></path>
  </svg>`;

class NewsMonitor {
  private articles: Article[] = [];
  private currentIndex: number = 0;
  private readonly slideDuration: number = 10000;
  private readonly pollIntervalMs: number = 5000;
  private lastTickTime: number = 0;
  private timeRemaining: number = 10000;
  private isPaused: boolean = false;
  private isSlideshowStarted: boolean = false;
  private controlsInitialized: boolean = false;
  private lastArticlesJson: string = '';
  private activeFill: HTMLElement | null = null;
  private qrCache: Map<string, string> = new Map();
  private currentHeadline: string = '';

  constructor() {
    this.init();
  }

  private async init() {
    this.renderSkeleton();
    this.startClock();

    await this.syncNews();
    setInterval(() => {
      void this.syncNews();
    }, this.pollIntervalMs);

    void document.fonts?.ready.then(() => {
      this.reapplyTitleKerning();
    });
  }

  private async fetchNews(): Promise<Article[] | null> {
    try {
      const response = await fetch(`/news.json?t=${Date.now()}`, { cache: 'no-store' });
      if (!response.ok) {
        return null;
      }

      const contentType = response.headers.get('content-type') || '';
      if (!contentType.includes('application/json')) {
        return null;
      }

      const data = await response.json();
      return Array.isArray(data) ? (data as Article[]) : null;
    } catch {
      return null;
    }
  }

  private async syncNews() {
    const fetchedArticles = await this.fetchNews();

    if (fetchedArticles === null) {
      if (this.articles.length === 0) {
        this.showState('waiting', 'ニュースデータの生成を待機しています');
      }
      return;
    }

    const serialized = JSON.stringify(fetchedArticles);
    if (serialized === this.lastArticlesJson && this.articles.length > 0) {
      return;
    }

    this.lastArticlesJson = serialized;
    this.articles = fetchedArticles;
    this.qrCache.clear();

    if (this.articles.length === 0) {
      this.showState('empty', '表示できるニュースがありません');
      return;
    }

    this.currentIndex = 0;
    this.timeRemaining = this.slideDuration;
    this.lastTickTime = performance.now();

    this.renderSlideFrame();
    this.renderCurrentArticle();
    this.renderSeekBar();

    if (!this.controlsInitialized) {
      this.setupControls();
      this.controlsInitialized = true;
    }

    if (!this.isSlideshowStarted) {
      this.startSlideshow();
      this.isSlideshowStarted = true;
    }
  }

  private renderSkeleton() {
    const app = document.getElementById('app');
    if (!app) return;

    app.innerHTML = `
      <div class="monitor">
        <div class="shape shape-circle" aria-hidden="true"></div>
        <div class="shape shape-bar" aria-hidden="true"></div>

        <section class="panel" id="panel" aria-live="polite"></section>

        <nav class="seek" id="seek" aria-label="記事の切り替え"></nav>
      </div>
    `;

    this.showState('loading', 'ニュースを読み込んでいます');
  }

  private renderSlideFrame() {
    const panel = document.getElementById('panel');
    if (!panel || document.getElementById('news-container')) return;

    panel.innerHTML = `
      <header class="panel-head">
        <div class="counter">
          <span class="counter-current" id="counter-current"></span>
          <span class="counter-total" id="counter-total"></span>
        </div>
        <div class="clock">
          <span class="clock-date" id="clock-date"></span>
          <span class="clock-time" id="clock-time"></span>
        </div>
      </header>

      <div class="slide-body" id="news-container">
        <h1 class="news-title" id="news-title"></h1>
      </div>

      <footer class="slide-meta" id="monitor-footer">
        <div class="meta-source">
          <span class="meta-source-name" id="meta-source"></span>
          <span class="meta-sep" id="meta-sep" aria-hidden="true"></span>
          <span class="meta-time" id="meta-time"></span>
        </div>
        <div class="qr">
          <img class="qr-img" id="qr-code-img" alt="">
        </div>
      </footer>
    `;

    this.updateClock();
  }

  private startClock() {
    setInterval(() => this.updateClock(), 1000);
  }

  private updateClock() {
    const dateEl = document.getElementById('clock-date');
    const timeEl = document.getElementById('clock-time');
    if (!dateEl || !timeEl) return;

    const now = new Date();
    dateEl.textContent = `${now.getMonth() + 1}/${now.getDate()} ${WEEKDAYS[now.getDay()]}`;
    timeEl.textContent = this.formatHourMinute(now);
  }

  private startSlideshow() {
    this.timeRemaining = this.slideDuration;
    this.lastTickTime = performance.now();
    this.tick();
  }

  private tick = async () => {
    if (this.isPaused || this.articles.length === 0) {
      this.lastTickTime = performance.now();
      requestAnimationFrame(this.tick);
      return;
    }

    const now = performance.now();
    const delta = now - this.lastTickTime;
    this.lastTickTime = now;

    this.timeRemaining -= delta;

    if (this.activeFill) {
      const elapsed = 1 - Math.max(0, this.timeRemaining / this.slideDuration);
      this.activeFill.style.width = `${elapsed * 100}%`;
    }

    if (this.timeRemaining <= 0) {
      await this.nextSlide();
    }
    requestAnimationFrame(this.tick);
  };

  private async nextSlide() {
    if (this.articles.length === 0) return;
    this.currentIndex = (this.currentIndex + 1) % this.articles.length;
    await this.transitionToCurrent('next');
  }

  private async prevSlide() {
    if (this.articles.length === 0) return;
    this.currentIndex = (this.currentIndex - 1 + this.articles.length) % this.articles.length;
    await this.transitionToCurrent('prev');
  }

  private async transitionToCurrent(direction: 'next' | 'prev' = 'next') {
    const container = document.getElementById('news-container');
    const footer = document.getElementById('monitor-footer');
    const targets = [container, footer].filter((el): el is HTMLElement => el !== null);

    const outClass = direction === 'next' ? 'slide-out-left' : 'slide-out-right';
    const inClass = direction === 'next' ? 'slide-in-right' : 'slide-in-left';

    this.timeRemaining = this.slideDuration;
    this.updateSeekBar();

    targets.forEach((el) => el.classList.add(outClass));
    await new Promise((resolve) => setTimeout(resolve, 300));

    this.renderCurrentArticle();

    container?.classList.remove(outClass);
    if (footer) {
      footer.classList.replace(outClass, inClass);
      setTimeout(() => {
        footer.classList.remove(inClass);
      }, 350);
    }

    this.timeRemaining = this.slideDuration;
    this.lastTickTime = performance.now();
  }

  private renderCurrentArticle() {
    if (this.articles.length === 0) return;

    const article = this.articles[this.currentIndex];
    const { headline, source } = this.parseTitle(article.title);

    this.setText('counter-current', String(this.currentIndex + 1).padStart(2, '0'));
    this.setText('counter-total', `/ ${this.articles.length}`);

    const titleEl = document.getElementById('news-title');
    if (titleEl) {
      titleEl.classList.toggle('is-long', headline.length > 40 && headline.length <= 64);
      titleEl.classList.toggle('is-very-long', headline.length > 64);
      this.renderAnimatedTitle(titleEl, headline);
    }

    this.setText('meta-source', source);
    this.setText('meta-time', this.formatPubDate(article.pub_date));
    const sep = document.getElementById('meta-sep');
    if (sep) sep.hidden = source === '';

    const qrImg = document.getElementById('qr-code-img') as HTMLImageElement | null;
    if (qrImg) {
      qrImg.alt = `${headline} の記事を開くQRコード`;
      const cached = this.qrCache.get(article.url);
      if (cached) {
        qrImg.src = cached;
      } else {
        const targetUrl = article.url;
        void this.getQrDataUrl(targetUrl).then((dataUrl) => {
          if (this.articles[this.currentIndex]?.url === targetUrl) {
            qrImg.src = dataUrl;
          }
        });
      }
    }

    this.preloadAdjacentQrCodes();
  }

  private async getQrDataUrl(articleUrl: string): Promise<string> {
    const cached = this.qrCache.get(articleUrl);
    if (cached) return cached;

    const svg = await QRCode.toString(articleUrl, {
      type: 'svg',
      margin: 0,
      color: {
        dark: '#111111',
        light: '#00000000',
      },
    });
    const dataUrl = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
    this.qrCache.set(articleUrl, dataUrl);
    return dataUrl;
  }

  private preloadAdjacentQrCodes() {
    const len = this.articles.length;
    if (len <= 1) return;

    const offsets = [1, 2, -1];
    for (const offset of offsets) {
      const idx = (this.currentIndex + offset + len) % len;
      void this.getQrDataUrl(this.articles[idx].url);
    }
  }

  private renderSeekBar() {
    const seek = document.getElementById('seek');
    if (!seek) return;

    seek.innerHTML = this.articles
      .map(
        (_, index) =>
          `<button class="seg" type="button" data-index="${index}" aria-label="${index + 1}件目"><span class="seg-fill"></span></button>`,
      )
      .join('');

    this.updateSeekBar();
  }

  private updateSeekBar() {
    const segments = document.querySelectorAll<HTMLElement>('#seek .seg');
    this.activeFill = null;

    segments.forEach((seg, index) => {
      const isActive = index === this.currentIndex;
      seg.classList.toggle('is-done', index < this.currentIndex);
      seg.classList.toggle('is-active', isActive);
      if (isActive) {
        seg.setAttribute('aria-current', 'true');
      } else {
        seg.removeAttribute('aria-current');
      }

      const fill = seg.querySelector<HTMLElement>('.seg-fill');
      if (!fill) return;
      fill.style.width = '';
      if (isActive) {
        fill.style.width = '0%';
        this.activeFill = fill;
      }
    });
  }

  private setPaused(paused: boolean) {
    this.isPaused = paused;
    document.getElementById('seek')?.classList.toggle('is-paused', paused);
  }

  private setupControls() {
    document.getElementById('seek')?.addEventListener('click', (e) => {
      const seg = (e.target as HTMLElement).closest<HTMLElement>('.seg');
      if (!seg) return;
      const index = parseInt(seg.dataset.index || '0', 10);
      if (index !== this.currentIndex && index < this.articles.length) {
        const direction = index > this.currentIndex ? 'next' : 'prev';
        this.currentIndex = index;
        void this.transitionToCurrent(direction);
      }
    });

    document.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowRight') {
        void this.nextSlide();
      } else if (e.key === 'ArrowLeft') {
        void this.prevSlide();
      } else if (e.key === ' ') {
        e.preventDefault();
        this.setPaused(!this.isPaused);
      }
    });

    const monitor = document.querySelector('.monitor');
    monitor?.addEventListener('mouseenter', () => this.setPaused(true));
    monitor?.addEventListener('mouseleave', () => {
      this.setPaused(false);
      this.lastTickTime = performance.now();
    });

    window.addEventListener('resize', () => {
      this.reapplyTitleKerning();
    });
  }

  private showState(kind: 'loading' | 'waiting' | 'empty', message: string) {
    const panel = document.getElementById('panel');
    const seek = document.getElementById('seek');
    if (!panel) return;

    const visual = kind === 'empty' ? EMPTY_ICON : '<div class="spinner" aria-hidden="true"></div>';
    panel.innerHTML = `
      <div class="state" role="status">
        ${visual}
        <p>${this.escapeHtml(message)}</p>
      </div>
    `;

    if (seek) seek.innerHTML = '';
    this.activeFill = null;
  }

  private segmentHeadlineTokens(headline: string): string[] {
    const rawPhrases = jaPhraseParser.parse(headline);
    const wordSegmenter =
      typeof Intl !== 'undefined' && 'Segmenter' in Intl
        ? new Intl.Segmenter('ja', { granularity: 'word' })
        : null;
    const closingPunct = /^[、。,.!?！？）」』】〕〉》・：；％%℃]+$/;
    const openingBrackets = /^[（「『【〔〈《]+$/;

    const tokens: string[] = [];
    for (const phrase of rawPhrases) {
      for (const part of phrase.split(/(\s+)/)) {
        if (!part) continue;
        if (/^\s+$/.test(part) || Array.from(part).length <= 14 || !wordSegmenter) {
          tokens.push(part);
          continue;
        }

        // 長すぎる複合語のみ辞書単位で細分化し、1行からはみ出さないようにする
        const subWords = Array.from(wordSegmenter.segment(part), (s) => s.segment);
        for (let i = 0; i < subWords.length; i++) {
          let w = subWords[i];
          if (openingBrackets.test(w) && i + 1 < subWords.length) {
            w += subWords[i + 1];
            i++;
          }
          while (i + 1 < subWords.length && closingPunct.test(subWords[i + 1])) {
            w += subWords[i + 1];
            i++;
          }
          tokens.push(w);
        }
      }
    }
    return tokens;
  }

  private renderAnimatedTitle(titleEl: HTMLElement, headline: string) {
    this.currentHeadline = headline;
    titleEl.setAttribute('aria-label', headline);
    titleEl.innerHTML = '';

    const tokens = this.segmentHeadlineTokens(headline);
    const visualRoot = document.createElement('span');
    visualRoot.setAttribute('aria-hidden', 'true');

    let charIndex = 0;
    let prevWasSpace = true;
    const openingBrackets = /^[（「『【〔〈《]+$/;
    const closingPunct = /^[、。,.!?！？）」』】〕〉》・：；％%℃]+$/;
    const charSpans: HTMLElement[] = [];
    const charValues: string[] = [];

    for (let i = 0; i < tokens.length; i++) {
      const token = tokens[i];
      if (/^\s+$/.test(token)) {
        visualRoot.appendChild(document.createTextNode(' '));
        prevWasSpace = true;
        continue;
      }

      // 始め括弧は後続語句へ、閉じ括弧・句読点は直前語句へ結合して禁則を保つ
      let group = token;
      if (openingBrackets.test(token) && i + 1 < tokens.length && !/^\s+$/.test(tokens[i + 1])) {
        group += tokens[i + 1];
        i++;
      }
      while (i + 1 < tokens.length && closingPunct.test(tokens[i + 1])) {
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

    const stepMs = Math.min(28, Math.max(12, Math.round(780 / Math.max(charIndex, 1))));
    titleEl.style.setProperty('--char-step', `${stepMs}ms`);
    titleEl.appendChild(visualRoot);

    this.applyTitleKerning(titleEl, charSpans, charValues);
  }

  private reapplyTitleKerning() {
    const titleEl = document.getElementById('news-title');
    if (!titleEl || !this.currentHeadline) return;

    const charSpans = Array.from(titleEl.querySelectorAll<HTMLElement>('.title-char'));
    if (charSpans.length === 0) return;

    const charValues = charSpans.map((el) => el.textContent ?? '');
    this.applyTitleKerning(titleEl, charSpans, charValues);
  }

  private applyTitleKerning(titleEl: HTMLElement, charSpans: HTMLElement[], charValues: string[]) {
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
    const jaRegex = /^[\u3041-\u3096\u30A1-\u30FA\u30FC\u4E00-\u9FFF\u3400-\u4DBF\uF900-\uFAFF]$/;
    const latinDigitRegex = /^[A-Za-z0-9]$/;

    // プレーンテキスト側で本来の palt + kern 座標を計測
    const textChunks: string[] = [];
    for (let i = 0; i < charValues.length; i++) {
      if (i > 0 && charSpans[i].dataset.afterSpace === '1') {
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
      if (i > 0 && charSpans[i].dataset.afterSpace === '1') {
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
      if (i > 0 && charSpans[i].dataset.afterSpace === '1') {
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
        (jaRegex.test(prevCh) && latinDigitRegex.test(currCh)) ||
        (latinDigitRegex.test(prevCh) && jaRegex.test(currCh));
      const autospacePx = isJaLatinBoundary ? fontSizePx * 0.1 : 0;
      const delta = trueStep - spanStep + autospacePx;

      if (Math.abs(delta) >= 0.05) {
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
      const sameLine = Math.abs(target.offsetTop - prev.offsetTop) < prev.offsetHeight * 0.6;
      if (!sameLine) {
        target.style.marginLeft = '';
      }
    }
  }

  private parseTitle(title: string): ParsedTitle {
    const separator = ' - ';
    const index = title.lastIndexOf(separator);
    if (index <= 0) {
      return { headline: title, source: '' };
    }
    return {
      headline: title.slice(0, index).trim(),
      source: title.slice(index + separator.length).trim(),
    };
  }

  private formatPubDate(dateStr: string): string {
    const date = new Date(dateStr);
    if (isNaN(date.getTime())) return dateStr;

    const now = new Date();
    const isToday =
      date.getFullYear() === now.getFullYear() &&
      date.getMonth() === now.getMonth() &&
      date.getDate() === now.getDate();
    const time = this.formatHourMinute(date);
    return isToday ? time : `${date.getMonth() + 1}/${date.getDate()} ${time}`;
  }

  private formatHourMinute(date: Date): string {
    const hours = String(date.getHours()).padStart(2, '0');
    const minutes = String(date.getMinutes()).padStart(2, '0');
    return `${hours}:${minutes}`;
  }

  private setText(id: string, text: string) {
    const el = document.getElementById(id);
    if (el) el.textContent = text;
  }

  private escapeHtml(str: string): string {
    return str
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }
}

document.addEventListener('DOMContentLoaded', () => {
  new NewsMonitor();
});
