import { Alert } from "@/components/ui/alert";
import { ApiError } from "@/lib/api";

/** Shows a failed request's message (and request ID for support). */
export function FormError({ error }: { error: unknown }) {
  if (!error) return null;
  const message =
    error instanceof ApiError
      ? error.code === "VALIDATION_ERROR" && error.details.length === 0
        ? "Please check the form."
        : error.message
      : "Something went wrong. Please try again.";
  return (
    <Alert variant="error">
      {message}
      {error instanceof ApiError && error.requestId && error.status >= 500 && (
        <span className="mt-1 block text-xs opacity-80">Request ID: {error.requestId}</span>
      )}
    </Alert>
  );
}
