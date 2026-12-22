/**
 * Error boundary for charts (P2.9, design §4.5.1).
 *
 * A throwing chart must never take the page down — the boundary renders
 * an inline error card with a Retry affordance; sibling panels are
 * unaffected (design §4.8 "section failure").
 */
import { Component, type ErrorInfo, type ReactNode } from "react";

interface ChartErrorBoundaryProps {
  title: string;
  onRetry?: () => void;
  children: ReactNode;
}

interface ChartErrorBoundaryState {
  hasError: boolean;
}

/**
 * Catch render errors inside a chart and show an inline error card.
 */
export class ChartErrorBoundary extends Component<
  ChartErrorBoundaryProps,
  ChartErrorBoundaryState
> {
  state: ChartErrorBoundaryState = { hasError: false };

  static getDerivedStateFromError(): ChartErrorBoundaryState {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    // Log identifiers, not payloads (working agreement §2).
    console.error("chart_render_error", { title: this.props.title, message: error.message, componentStack: info.componentStack });
  }

  private handleRetry = (): void => {
    this.setState({ hasError: false });
    this.props.onRetry?.();
  };

  render(): ReactNode {
    if (this.state.hasError) {
      return (
        <div
          role="alert"
          className="flex h-64 w-full flex-col items-center justify-center gap-2 rounded-medium bg-warning-50 text-warning-700"
        >
          <p className="text-small">Couldn&apos;t render this chart.</p>
          {this.props.onRetry && (
            <button
              type="button"
              onClick={this.handleRetry}
              className="rounded-small border-1 border-warning-500 px-3 py-1 text-small hover:bg-warning-100"
            >
              Retry
            </button>
          )}
        </div>
      );
    }
    return this.props.children;
  }
}
