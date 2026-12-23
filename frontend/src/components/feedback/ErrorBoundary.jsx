import React from "react";

import ErrorMessage from "./ErrorMessage.jsx";

export default class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  handleReset = () => {
    this.setState({ hasError: false });
    this.props.onReset?.();
  };

  render() {
    if (this.state.hasError) {
      return (
        <div className="container kb-container py-5">
          <ErrorMessage
            title="Unexpected display error"
            message="An unexpected error occurred while rendering this view."
            onRetry={this.handleReset}
            retryLabel="Reload section"
          />
        </div>
      );
    }
    return this.props.children;
  }
}
