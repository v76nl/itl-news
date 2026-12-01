import QRCode from 'qrcode';

const QR_DARK = '#111111';
const QR_LIGHT_TRANSPARENT = '#00000000';

/** 記事URLのQRコードをSVGのdata URLとして作り、URLごとに使い回す。 */
export class QrCodeCache {
  private cache: Map<string, string> = new Map();

  get(url: string): string | undefined {
    return this.cache.get(url);
  }

  clear() {
    this.cache.clear();
  }

  async getDataUrl(url: string): Promise<string> {
    const cached = this.cache.get(url);
    if (cached) return cached;

    const svg = await QRCode.toString(url, {
      type: 'svg',
      margin: 0,
      color: {
        dark: QR_DARK,
        light: QR_LIGHT_TRANSPARENT,
      },
    });
    const dataUrl = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
    this.cache.set(url, dataUrl);
    return dataUrl;
  }
}
