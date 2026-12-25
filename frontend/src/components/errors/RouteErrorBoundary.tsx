/**
 * Route-level error boundary (P2.10, design §4.8 "page failure").
 *
 * A page-level 500 renders the fallback with the ticker still visible,
 * [Retry] and [Back to dashboard]; the navbar lives outside the boundary
 * and always survives.
 */
import {
  ArrowLeft,
  ArrowsRotateRight,
  TriangleExclamation,
} from "@gravity-ui/icons";
import { Button } from "@heroui/react";
import { Component, type ErrorInfo, type ReactNode } from "react";

interface RouteErrorBoundaryProps {
  /** The ticker (or page name) kept visible in the fallback. */
  ticker?: string;
  onRetry?: () => void;
  /** Navigate back to the dashboard (the app routes on state, not the URL hash). */
  onBack?: () => void;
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
    this.setState({ hasError: false });
    this.props.onBack?.();
  };

  render(): ReactNode {
    if (this.state.hasError) {
      return (
        <div className="mx-auto max-w-2xl px-4 py-16">
          <div
            role="alert"
            className="bg-surface border-danger/30 flex flex-col items-center gap-4 rounded-3xl border p-10 text-center shadow-sm"
          >
            <span className="bg-danger-soft text-danger-soft-foreground grid size-14 place-items-center rounded-2xl">
              <TriangleExclamation className="size-7" />
            </span>
            <h2 className="text-xl font-semibold tracking-tight">
              Something went wrong
            </h2>
            {this.props.ticker && (
              <p className="text-muted text-sm">
                The page for{" "}
                <strong className="text-foreground">{this.props.ticker}</strong>{" "}
                failed to load.
              </p>
            )}
            <div className="flex gap-2">
              <Button variant="primary" onPress={this.handleRetry}>
                <ArrowsRotateRight className="size-4" />
                Retry
              </Button>
              <Button variant="secondary" onPress={this.handleBack}>
                <ArrowLeft className="size-4" />
                Back to dashboard
              </Button>
            </div>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
