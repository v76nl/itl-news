import './signage.css';
import { escapeHtml, formatClockDate, formatHourMinute, formatPubDate } from './format';
import { displayTitle, fetchNews, signageArticles, type Article } from './news';
import { QrCodeCache } from './qr';
import { startSun } from './sun';
import { reapplyTitleKerning, renderAnimatedTitle } from './title-layout';


const SLIDE_DURATION_MS = 10000;
const POLL_INTERVAL_MS = 5000;
const CLOCK_INTERVAL_MS = 1000;
// signage.css の .slide-out-* の transition (0.3s) と .slide-in-* の animation (0.35s) に合わせる
const SLIDE_OUT_MS = 300;
const SLIDE_IN_MS = 350;
// 見出しの文字数に応じて文字を小さくするしきい値 (style.css の .is-long / .is-very-long)
const LONG_TITLE_CHARS = 40;
const VERY_LONG_TITLE_CHARS = 64;
// 表示中の記事の前後で、先にQRコードを作っておく記事の位置
const QR_PRELOAD_OFFSETS = [1, 2, -1];

const EMPTY_ICON = `
  <svg class="state-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true">
    <rect x="3" y="4" width="18" height="16"></rect>
    <path d="M7 9h10M7 13h6"></path>
  </svg>`;

/** 一覧ページのアドレスを、スマホで打ち込める短い形 (https:// と末尾の / を除く) で返す。サイネージと一覧は同じ場所に置いている */
function listPageAddress(): string {
  const list = new URL('.', window.location.href);
  return `${list.host}${list.pathname}`.replace(/\/$/, '');
}

class NewsMonitor {
  private articles: Article[] = [];
  private currentIndex: number = 0;
  private lastTickTime: number = 0;
  private timeRemaining: number = SLIDE_DURATION_MS;
  private isPaused: boolean = false;
  private isSlideshowStarted: boolean = false;
  private controlsInitialized: boolean = false;
  private lastArticlesJson: string = '';
  private activeFill: HTMLElement | null = null;
  private qrCodes = new QrCodeCache();

  constructor() {
    this.init();
  }

  private async init() {
    this.renderSkeleton();
    const circle = document.querySelector<HTMLElement>('.shape-circle');
    if (circle) startSun(circle);
    this.startClock();

    await this.syncNews();
    setInterval(() => {
      void this.syncNews();
    }, POLL_INTERVAL_MS);

    void document.fonts?.ready.then(() => {
      this.reapplyTitleKerning();
    });
  }

  private async syncNews() {
    const allArticles = await fetchNews();

    if (allArticles === null) {
      if (this.articles.length === 0) {
        this.showState('waiting', 'ニュースデータの生成を待機しています');
      }
      return;
    }

    const fetchedArticles = signageArticles(allArticles);
    const serialized = JSON.stringify(fetchedArticles);
    if (serialized === this.lastArticlesJson && this.articles.length > 0) {
      return;
    }

    this.lastArticlesJson = serialized;
    this.articles = fetchedArticles;
    this.qrCodes.clear();

    if (this.articles.length === 0) {
      this.showState('empty', '表示できるニュースがありません');
      return;
    }

    this.currentIndex = 0;
    this.timeRemaining = SLIDE_DURATION_MS;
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

        <div class="brand">
          <img class="brand-logo" src="./favicon.svg" alt="" aria-hidden="true" />
          <span class="brand-name"><span class="brand-accent">i</span>TL <span class="brand-sub">News</span></span>
        </div>

        <p class="page-url">${listPageAddress()}</p>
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
    setInterval(() => this.updateClock(), CLOCK_INTERVAL_MS);
  }

  private updateClock() {
    const dateEl = document.getElementById('clock-date');
    const timeEl = document.getElementById('clock-time');
    if (!dateEl || !timeEl) return;

    const now = new Date();
    dateEl.textContent = formatClockDate(now);
    timeEl.textContent = formatHourMinute(now);
  }

  private startSlideshow() {
    this.timeRemaining = SLIDE_DURATION_MS;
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
      const elapsed = 1 - Math.max(0, this.timeRemaining / SLIDE_DURATION_MS);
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

    this.timeRemaining = SLIDE_DURATION_MS;
    this.updateSeekBar();

    targets.forEach((el) => el.classList.add(outClass));
    await new Promise((resolve) => setTimeout(resolve, SLIDE_OUT_MS));

    this.renderCurrentArticle();

    container?.classList.remove(outClass);
    if (footer) {
      footer.classList.replace(outClass, inClass);
      setTimeout(() => {
        footer.classList.remove(inClass);
      }, SLIDE_IN_MS);
    }

    this.timeRemaining = SLIDE_DURATION_MS;
    this.lastTickTime = performance.now();
  }

  private renderCurrentArticle() {
    if (this.articles.length === 0) return;

    const article = this.articles[this.currentIndex];
    const { headline, source } = displayTitle(article);

    this.setText('counter-current', String(this.currentIndex + 1).padStart(2, '0'));
    this.setText('counter-total', `/ ${this.articles.length}`);

    const titleEl = document.getElementById('news-title');
    if (titleEl) {
      titleEl.classList.toggle('is-long', headline.length > LONG_TITLE_CHARS && headline.length <= VERY_LONG_TITLE_CHARS);
      titleEl.classList.toggle('is-very-long', headline.length > VERY_LONG_TITLE_CHARS);
      renderAnimatedTitle(titleEl, headline);
    }

    this.setText('meta-source', source);
    this.setText('meta-time', formatPubDate(article.pub_date));
    const sep = document.getElementById('meta-sep');
    if (sep) sep.hidden = source === '';

    const qrImg = document.getElementById('qr-code-img') as HTMLImageElement | null;
    if (qrImg) {
      qrImg.alt = `${headline} の記事を開くQRコード`;
      const cached = this.qrCodes.get(article.url);
      if (cached) {
        qrImg.src = cached;
      } else {
        const targetUrl = article.url;
        void this.qrCodes.getDataUrl(targetUrl).then((dataUrl) => {
          if (this.articles[this.currentIndex]?.url === targetUrl) {
            qrImg.src = dataUrl;
          }
        });
      }
    }

    this.preloadAdjacentQrCodes();
  }

  private preloadAdjacentQrCodes() {
    const len = this.articles.length;
    if (len <= 1) return;

    for (const offset of QR_PRELOAD_OFFSETS) {
      const idx = (this.currentIndex + offset + len) % len;
      void this.qrCodes.getDataUrl(this.articles[idx].url);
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
        <p>${escapeHtml(message)}</p>
      </div>
    `;

    if (seek) seek.innerHTML = '';
    this.activeFill = null;
  }

  private reapplyTitleKerning() {
    const titleEl = document.getElementById('news-title');
    if (titleEl) reapplyTitleKerning(titleEl);
  }

  private setText(id: string, text: string) {
    const el = document.getElementById(id);
    if (el) el.textContent = text;
  }
}

document.addEventListener('DOMContentLoaded', () => {
  new NewsMonitor();
});
