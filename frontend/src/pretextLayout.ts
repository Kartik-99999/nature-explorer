import { layout, prepare, type PreparedText } from '@chenglou/pretext';

interface MeasuredTarget {
  el: HTMLElement;
  prepared: PreparedText;
  lineHeightPx: number;
}

/**
 * Compute and maintain jitter-free text heights for annotated [data-pretext] blocks
 * using Pretext after web fonts are ready.
 */
export class PretextLayoutManager {
  private targets: MeasuredTarget[] = [];
  private observer: ResizeObserver | null = null;
  private fontsReady = false;

  async init(): Promise<void> {
    if (typeof document === 'undefined' || !('fonts' in document)) {
      return;
    }
    try {
      await document.fonts.ready;
      this.fontsReady = true;
    } catch {
      this.fontsReady = false;
    }

    if (typeof ResizeObserver !== 'undefined') {
      this.observer = new ResizeObserver(() => {
        this.relayout();
      });
      if (document.body) {
        this.observer.observe(document.body);
      }
    }
  }

  refreshTargets(root: ParentNode = document): void {
    if (!this.fontsReady || typeof getComputedStyle === 'undefined') {
      return;
    }
    const nodes = root.querySelectorAll<HTMLElement>('[data-pretext]');
    this.targets = [];
    for (const el of nodes) {
      const text = (el.textContent ?? '').trim();
      if (!text) continue;
      const computed = getComputedStyle(el);
      const font = computed.font || '14px "Source Sans 3", sans-serif';
      const lineHeight = parseFloat(computed.lineHeight) || 20;
      try {
        const prepared = prepare(text, font);
        this.targets.push({ el, prepared, lineHeightPx: lineHeight });
      } catch {
        // Gracefully skip if element font string cannot be measured in test jsdom
      }
    }
    this.relayout();
  }

  relayout(): void {
    for (const item of this.targets) {
      const width = item.el.clientWidth;
      if (width <= 0) continue;
      try {
        const result = layout(item.prepared, width, item.lineHeightPx);
        item.el.style.minHeight = `${Math.ceil(result.height)}px`;
      } catch {
        // Keep natural browser flow on fallback
      }
    }
  }

  destroy(): void {
    this.observer?.disconnect();
    this.observer = null;
    this.targets = [];
  }
}
