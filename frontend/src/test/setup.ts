import "@testing-library/jest-dom/vitest";

// Node 25 ships an experimental global `localStorage` that shadows jsdom's
// and lacks `clear()`. Install a spec-compliant in-memory Storage instead.
if (
  typeof window !== "undefined" &&
  typeof window.localStorage?.clear !== "function"
) {
  class MemoryStorage implements Storage {
    private store = new Map<string, string>();
    get length(): number {
      return this.store.size;
    }
    clear(): void {
      this.store.clear();
    }
    getItem(key: string): string | null {
      return this.store.has(key) ? (this.store.get(key) as string) : null;
    }
    key(index: number): string | null {
      return Array.from(this.store.keys())[index] ?? null;
    }
    removeItem(key: string): void {
      this.store.delete(key);
    }
    setItem(key: string, value: string): void {
      this.store.set(key, String(value));
    }
  }
  const storage = new MemoryStorage();
  Object.defineProperty(window, "localStorage", {
    configurable: true,
    value: storage,
  });
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: storage,
  });
}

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

// jsdom lacks the Web Animations API; react-aria (HeroUI Tabs/overlays)
// awaits `element.getAnimations()` during transitions.
if (typeof Element !== "undefined" && !Element.prototype.getAnimations) {
  Element.prototype.getAnimations = () => [];
}
