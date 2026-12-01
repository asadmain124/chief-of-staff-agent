import { Component, type ErrorInfo, type ReactNode } from "react";

/** If a screen fails to draw, show a way back instead of a blank window. Nothing is lost: all data lives in the engine. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Chief of Staff screen error", error, info.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="welcome">
        <div className="empty">
          <div className="ring">!</div>
          <h3>This screen ran into a problem</h3>
          <p>Your data is safe. It is kept by the app's engine, not by this screen.</p>
          <p className="mono faint" style={{ maxWidth: 520 }}>{this.state.error.message}</p>
          <div className="row" style={{ marginTop: 12 }}>
            <button className="btn primary" onClick={() => { window.location.hash = "#/today"; window.location.reload(); }}>Back to Today</button>
            <button className="btn" onClick={() => this.setState({ error: null })}>Try again</button>
          </div>
        </div>
      </div>
    );
  }
}
