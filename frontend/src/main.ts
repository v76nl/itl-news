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
  private readonly slideDuration: number = 10000; // 10 seconds
  private lastTickTime: number = 0;
  private timeRemaining: number = 10000;
  private isPaused: boolean = false;

  constructor() {
    this.init();
  }

  private async init() {
    // Inject base HTML structure
    this.renderSkeleton();
    
    // Start clock
    this.startClock();

    // Fetch news data
    try {
      const response = await fetch('/news.json');
      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`);
      }
      this.articles = await response.json();
      
      if (this.articles.length === 0) {
        this.showEmptyState('表示できるニュースがありません。');
        return;
      }

      this.renderCurrentArticle();
      this.renderDots();
      this.startSlideshow();
      this.setupControls();
    } catch (error) {
      console.error('Failed to load news:', error);
      this.showEmptyState('ニュースデータの取得に失敗しました。');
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
          <div class="header-logo">
            <span class="logo-dot animate-pulse"></span>
            <span class="logo-text">iTL NEWS BOARD</span>
          </div>
          <div class="header-ticker">
            <span class="ticker-label">LATEST NEWS</span>
            <span class="ticker-divider">/</span>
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
            <div class="placeholder-header">
              <svg class="placeholder-icon" viewBox="0 0 24 24">
                <path fill="currentColor" d="M19 3H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm-5 14H7v-2h7v2zm3-4H7v-2h10v2zm0-4H7V7h10v2z"/>
              </svg>
              <span>ARTICLE DETAILS</span>
            </div>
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

  private tick = () => {
    if (this.isPaused) {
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
      this.nextSlide();
    } else {
      requestAnimationFrame(this.tick);
    }
  };

  private async nextSlide() {
    this.currentIndex = (this.currentIndex + 1) % this.articles.length;
    await this.transitionToCurrent();
  }

  private async prevSlide() {
    this.currentIndex = (this.currentIndex - 1 + this.articles.length) % this.articles.length;
    await this.transitionToCurrent();
  }

  private async transitionToCurrent() {
    const container = document.getElementById('news-container');
    const footer = document.getElementById('monitor-footer');
    
    // Add fade-out animation
    if (container) container.classList.add('fade-out');
    if (footer) footer.classList.add('fade-out');
    
    // Wait for animation to finish (300ms)
    await new Promise(resolve => setTimeout(resolve, 300));
    
    this.renderCurrentArticle();
    this.updateActiveDot();

    // Remove fade-out and trigger fade-in
    if (container) {
      container.classList.remove('fade-out');
      container.classList.add('fade-in');
    }
    if (footer) {
      footer.classList.remove('fade-out');
      footer.classList.add('fade-in');
    }

    // Clean up fade-in class after transition finishes
    setTimeout(() => {
      if (container) container.classList.remove('fade-in');
      if (footer) footer.classList.remove('fade-in');
    }, 300);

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
        <div class="news-category">IT & TECHNOLOGY</div>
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

    // Make dots clickable
    dotsContainer.addEventListener('click', (e) => {
      const target = e.target as HTMLElement;
      if (target.classList.contains('dot')) {
        const index = parseInt(target.getAttribute('data-index') || '0', 10);
        if (index !== this.currentIndex) {
          this.currentIndex = index;
          this.transitionToCurrent();
        }
      }
    });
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

  private showEmptyState(message: string) {
    const container = document.getElementById('news-container');
    const footer = document.getElementById('monitor-footer');
    if (container) {
      container.innerHTML = `
        <div class="empty-state">
          <svg class="empty-icon" viewBox="0 0 24 24">
            <path fill="currentColor" d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm1 15h-2v-2h2v2zm0-4h-2V7h2v6z"/>
          </svg>
          <p>${message}</p>
        </div>
      `;
    }
    if (footer) {
      footer.style.display = 'none';
    }
  }

  private formatDate(dateStr: string): string {
    try {
      const date = new Date(dateStr);
      if (isNaN(date.getTime())) return dateStr;
      return date.toLocaleString('ja-JP', {
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
        hour12: false
      });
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
