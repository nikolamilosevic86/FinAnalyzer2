/**
 * Route-level error boundary (P2.10, design §4.8 "page failure").
 *
 * A page-level 500 renders the fallback with the ticker still visible,
 * [Retry] and [Back to dashboard]; the navbar lives outside the boundary
 * and always survives.
 */
import { Component, type ErrorInfo, type ReactNode } from "react";

interface RouteErrorBoundaryProps {
  /** The ticker (or page name) kept visible in the fallback. */
  ticker?: string;
  onRetry?: () => void;
  children: ReactNode;
}

interface RouteErrorBoundaryState {
  hasError: boolean;
  correlationId?: string;
}

/**
 * Top-level boundary for one route; never swallows the navbar.
 */
export class RouteErrorBoundary extends Component<
  RouteErrorBoundaryProps,
  RouteErrorBoundaryState
> {
  state: RouteErrorBoundaryState = { hasError: false };

  static getDerivedStateFromError(): RouteErrorBoundaryState {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    // Log identifiers, not payloads (working agreement §2).
    console.error("route_render_error", {
      ticker: this.props.ticker,
      message: error.message,
      componentStack: info.componentStack,
    });
  }

  private handleRetry = (): void => {
    this.setState({ hasError: false });
    this.props.onRetry?.();
  };

  private handleBack = (): void => {
    window.location.hash = "#/dashboard";
  };

  render(): ReactNode {
    if (this.state.hasError) {
      return (
        <div
          role="alert"
          className="m-4 flex flex-col items-center gap-3 rounded-large border-1 border-danger-300 bg-danger-50 p-8 text-danger-700"
        >
          <h2 className="text-large font-medium">Something went wrong</h2>
          {this.props.ticker && (
            <p className="text-small">
              The page for <strong>{this.props.ticker}</strong> failed to load.
            </p>
          )}
          <div className="flex gap-2">
            <button
              type="button"
              onClick={this.handleRetry}
              className="rounded-small border-1 border-current px-3 py-1 text-small hover:bg-default-100"
            >
              Retry
            </button>
            <button
              type="button"
              onClick={this.handleBack}
              className="rounded-small border-1 border-current px-3 py-1 text-small hover:bg-default-100"
            >
              Back to dashboard
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
