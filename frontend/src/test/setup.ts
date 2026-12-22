import "@testing-library/jest-dom/vitest";

// jsdom does not implement matchMedia; Recharts and the chart kit's
// prefers-reduced-motion handling need it.
if (typeof window !== "undefined" && !window.matchMedia) {
  window.matchMedia = ((query: string) =>
    ({
      matches: false,
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }) as MediaQueryList) as typeof window.matchMedia;
}

// jsdom lacks ResizeObserver, which Recharts' ResponsiveContainer needs —
// and the stub must actually deliver a size, or the container renders a
// 0-width chart forever. Recharts measures via clientWidth/clientHeight,
// so those are stubbed too.
if (typeof window !== "undefined" && !window.ResizeObserver) {
  class ResizeObserverStub implements ResizeObserver {
    private callback: ResizeObserverCallback;

    constructor(callback: ResizeObserverCallback) {
      this.callback = callback;
    }

    observe(target: Element): void {
      const entry = {
        target,
        contentRect: target.getBoundingClientRect(),
        borderBoxSize: [],
        contentBoxSize: [],
        devicePixelContentBoxSize: [],
      } as unknown as ResizeObserverEntry;
      queueMicrotask(() => this.callback([entry], this));
    }

    unobserve(): void {}

    disconnect(): void {}
  }
  window.ResizeObserver = ResizeObserverStub;

  // jsdom reports 0 for layout reads; Recharts measures clientWidth.
  Object.defineProperty(HTMLElement.prototype, "clientWidth", {
    configurable: true,
    get(this: HTMLElement) {
      return 600;
    },
  });
  Object.defineProperty(HTMLElement.prototype, "clientHeight", {
    configurable: true,
    get(this: HTMLElement) {
      return 256;
    },
  });
}
