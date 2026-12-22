/**
 * Error boundary for charts (P2.9, design §4.5.1).
 *
 * A throwing chart must never take the page down — the boundary renders
 * an inline error card with a Retry affordance; sibling panels are
 * unaffected (design §4.8 "section failure").
 */
import { Component, type ErrorInfo, type ReactNode } from "react";
import { InlineError } from "../ui/InlineError";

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
    console.error("chart_render_error", {
      title: this.props.title,
      message: error.message,
      componentStack: info.componentStack,
    });
  }

  private handleRetry = (): void => {
    this.setState({ hasError: false });
    this.props.onRetry?.();
  };

  render(): ReactNode {
    if (this.state.hasError) {
      return (
        <InlineError
          message="Couldn't render this chart."
          onRetry={this.props.onRetry ? this.handleRetry : undefined}
        />
      );
    }
    return this.props.children;
  }
}
