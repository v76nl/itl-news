import './style.css';

interface Article {
  title: string;
  url: string;
  pub_date: string;
  reason: string;
}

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

  constructor() {
    this.init();
  }

  private async init() {
    // Inject base HTML structure
    this.renderSkeleton();
    
    // Start clock
    this.startClock();

    await this.syncNews();
    setInterval(() => {
      void this.syncNews();
    }, this.pollIntervalMs);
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
        this.showWaitingState('ニュースデータの生成を待機しています...');
      }
      return;
    }

    const serialized = JSON.stringify(fetchedArticles);
    if (serialized === this.lastArticlesJson && this.articles.length > 0) {
      return;
    }

    this.lastArticlesJson = serialized;
    this.articles = fetchedArticles;

    if (this.articles.length === 0) {
      this.showEmptyState('表示できるニュースがありません。');
      return;
    }

    this.currentIndex = 0;
    this.timeRemaining = this.slideDuration;
    this.lastTickTime = performance.now();

    this.renderCurrentArticle();
    this.renderDots();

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
      <div class="monitor-container">
        <div class="grid-overlay"></div>
        
        <!-- Header -->
        <header class="monitor-header">
          <div class="header-ticker">
            <span class="ticker-count" id="news-counter">LOADING...</span>
          </div>
          <div class="header-clock" id="live-clock">--/--/-- --:--:--</div>
        </header>

        <!-- Progress bar -->
        <div class="progress-bar-container">
          <div class="progress-bar" id="progress-bar" style="width: 0%;"></div>
        </div>

        <!-- Main News Card Area -->
        <main class="monitor-content" id="news-container">
          <div class="loading-state">
            <div class="spinner"></div>
            <p>ニュースを読み込んでいます...</p>
          </div>
        </main>

        <!-- Bottom Panel -->
        <footer class="monitor-footer" id="monitor-footer" style="display: none;">
          <!-- Left: Details Placeholder -->
          <div class="detail-placeholder">
            <div class="placeholder-body">
              <p>【将来的な記事詳細の配置スペース】</p>
              <p class="placeholder-sub">ここにAIによる記事の要約や関連タグ、主要な文脈解説が自動的にレイアウトされます。</p>
            </div>
          </div>

          <!-- Right: QR Code -->
          <div class="qr-card" id="qr-card">
            <div class="qr-code-wrapper">
              <img class="qr-code-img" id="qr-code-img" src="" alt="QR Code">
            </div>
            <div class="qr-info">
              <div class="qr-title">スマホで読む</div>
              <div class="qr-desc">QRをスキャンして記事ソースを開く</div>
            </div>
          </div>
        </footer>
        
        <!-- Navigation Indicators -->
        <div class="navigation-dots" id="nav-dots"></div>
      </div>
    `;
  }

  private startClock() {
    const clockEl = document.getElementById('live-clock');
    if (!clockEl) return;

    const updateClock = () => {
      const now = new Date();
      const year = now.getFullYear();
      const month = String(now.getMonth() + 1).padStart(2, '0');
      const date = String(now.getDate()).padStart(2, '0');
      const hours = String(now.getHours()).padStart(2, '0');
      const minutes = String(now.getMinutes()).padStart(2, '0');
      const seconds = String(now.getSeconds()).padStart(2, '0');
      
      clockEl.textContent = `${year}/${month}/${date} ${hours}:${minutes}:${seconds}`;
    };

    updateClock();
    setInterval(updateClock, 1000);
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

    // Update Progress Bar
    const progressBar = document.getElementById('progress-bar');
    if (progressBar) {
      const percentage = Math.max(0, (this.timeRemaining / this.slideDuration) * 100);
      progressBar.style.width = `${100 - percentage}%`;
    }

    if (this.timeRemaining <= 0) {
      await this.nextSlide();
      requestAnimationFrame(this.tick);
    } else {
      requestAnimationFrame(this.tick);
    }
  };

  private async nextSlide() {
    if (this.articles.length === 0) return;
    this.currentIndex = (this.currentIndex + 1) % this.articles.length;
    await this.transitionToCurrent("next");
  }

  private async prevSlide() {
    if (this.articles.length === 0) return;
    this.currentIndex = (this.currentIndex - 1 + this.articles.length) % this.articles.length;
    await this.transitionToCurrent("prev");
  }

  private async transitionToCurrent(direction: "next" | "prev" = "next") {
    const container = document.getElementById("news-container");
    const footer = document.getElementById("monitor-footer");

    const outClass = direction === "next" ? "slide-out-left" : "slide-out-right";
    const inClass = direction === "next" ? "slide-in-right" : "slide-in-left";

    // Add slide-out animation
    if (container) container.classList.add(outClass);
    if (footer) footer.classList.add(outClass);

    // Wait for animation to finish (300ms)
    await new Promise((resolve) => setTimeout(resolve, 300));

    this.renderCurrentArticle();
    this.updateActiveDot();

    // Remove slide-out and trigger slide-in
    if (container) {
      container.classList.remove(outClass);
      container.classList.add(inClass);
    }
    if (footer) {
      footer.classList.remove(outClass);
      footer.classList.add(inClass);
    }

    // Clean up slide-in class after transition finishes
    setTimeout(() => {
      if (container) container.classList.remove(inClass);
      if (footer) footer.classList.remove(inClass);
    }, 350);

    // Reset progress
    this.timeRemaining = this.slideDuration;
    this.lastTickTime = performance.now();
  }

  private renderCurrentArticle() {
    const container = document.getElementById('news-container');
    const footer = document.getElementById('monitor-footer');
    const counter = document.getElementById('news-counter');
    const qrImg = document.getElementById('qr-code-img') as HTMLImageElement;
    
    if (!container || this.articles.length === 0) return;

    const article = this.articles[this.currentIndex];

    // Update Counter
    if (counter) {
      counter.textContent = `${this.currentIndex + 1} / ${this.articles.length}`;
    }

    // Render Title Area
    container.innerHTML = `
      <div class="news-card">
        <h1 class="news-title">${this.escapeHtml(article.title)}</h1>
        <div class="news-date">配信日時: ${this.formatDate(article.pub_date)}</div>
      </div>
    `;

    // Update QR Code
    if (qrImg) {
      // Use qrserver api to render QR code dynamically
      qrImg.src = `https://api.qrserver.com/v1/create-qr-code/?size=200x200&data=${encodeURIComponent(article.url)}`;
    }

    // Show footer panel
    if (footer) {
      footer.style.display = 'grid';
    }
  }

  private renderDots() {
    const dotsContainer = document.getElementById('nav-dots');
    if (!dotsContainer) return;

    dotsContainer.innerHTML = this.articles
      .map((_, index) => `<span class="dot ${index === this.currentIndex ? 'active' : ''}" data-index="${index}"></span>`)
      .join('');
  }

  private updateActiveDot() {
    const dots = document.querySelectorAll('#nav-dots .dot');
    dots.forEach((dot, index) => {
      if (index === this.currentIndex) {
        dot.classList.add('active');
      } else {
        dot.classList.remove('active');
      }
    });
  }

  private setupControls() {
    const dotsContainer = document.getElementById('nav-dots');
    if (dotsContainer) {
      dotsContainer.addEventListener("click", (e) => {
        const target = e.target as HTMLElement;
        if (target.classList.contains("dot")) {
          const index = parseInt(target.getAttribute("data-index") || "0", 10);
          if (index !== this.currentIndex && index < this.articles.length) {
            const direction = index > this.currentIndex ? "next" : "prev";
            this.currentIndex = index;
            this.transitionToCurrent(direction);
          }
        }
      });
    }

    // Keyboard Navigation
    document.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowRight') {
        this.nextSlide();
      } else if (e.key === 'ArrowLeft') {
        this.prevSlide();
      } else if (e.key === ' ') {
        e.preventDefault();
        this.isPaused = !this.isPaused;
        const progressBar = document.getElementById('progress-bar');
        if (progressBar) {
          if (this.isPaused) {
            progressBar.classList.add('paused');
          } else {
            progressBar.classList.remove('paused');
          }
        }
      }
    });

    // Pause on hover
    const monitorContainer = document.querySelector('.monitor-container');
    if (monitorContainer) {
      monitorContainer.addEventListener('mouseenter', () => {
        this.isPaused = true;
      });
      monitorContainer.addEventListener('mouseleave', () => {
        this.isPaused = false;
        this.lastTickTime = performance.now(); // Reset tick time delta
      });
    }
  }

  private showWaitingState(message: string) {
    const container = document.getElementById('news-container');
    const footer = document.getElementById('monitor-footer');
    const counter = document.getElementById('news-counter');
    const dotsContainer = document.getElementById('nav-dots');
    if (counter) {
      counter.textContent = 'WAITING...';
    }
    if (container) {
      container.innerHTML = `
        <div class="loading-state">
          <div class="spinner"></div>
          <p>${this.escapeHtml(message)}</p>
        </div>
      `;
    }
    if (dotsContainer) {
      dotsContainer.innerHTML = '';
    }
    if (footer) {
      footer.style.display = 'none';
    }
  }

  private showEmptyState(message: string) {
    const container = document.getElementById('news-container');
    const footer = document.getElementById('monitor-footer');
    const counter = document.getElementById('news-counter');
    const dotsContainer = document.getElementById('nav-dots');
    if (counter) {
      counter.textContent = '0 / 0';
    }
    if (container) {
      container.innerHTML = `
        <div class="empty-state">
          <svg class="empty-icon" viewBox="0 0 24 24">
            <path fill="currentColor" d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm1 15h-2v-2h2v2zm0-4h-2V7h2v6z"/>
          </svg>
          <p>${this.escapeHtml(message)}</p>
        </div>
      `;
    }
    if (dotsContainer) {
      dotsContainer.innerHTML = '';
    }
    if (footer) {
      footer.style.display = 'none';
    }
  }

  private formatDate(dateStr: string): string {
    try {
      const date = new Date(dateStr);
      if (isNaN(date.getTime())) return dateStr;
      const month = date.getMonth() + 1;
      const day = date.getDate();
      const hour = date.getHours();
      const minute = String(date.getMinutes()).padStart(2, '0');
      return `${month}月${day}日 ${hour}時${minute}分`;
    } catch {
      return dateStr;
    }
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
