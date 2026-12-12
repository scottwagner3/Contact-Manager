import {useEffect, useState} from "react";
import {api, errorMessage, type OperationStatus} from "./api";

export function useOperation() {
  const [id, setId] = useState("");
  const [status, setStatus] = useState<OperationStatus | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!id) return;
    const controller = new AbortController();
    let timer: number;
    async function poll() {
      try {
        const latest = await api.operationStatus(id, controller.signal);
        if (latest.stage && !controller.signal.aborted) setStatus(latest);
      } catch {
        // The operation response still reports the outcome if polling fails.
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(poll, 400);
      }
    }
    void poll();
    return () => {controller.abort(); window.clearTimeout(timer);};
  }, [id]);

  return {
    status, error,
    start() {
      const identifier = crypto.randomUUID().replaceAll("-", "");
      setStatus(null);
      setError("");
      setId(identifier);
      return identifier;
    },
    finish() {setId(""); setStatus(null); setError("");},
    async cancel() {
      try {
        const latest = await api.cancelOperation(id);
        if (latest.stage) setStatus(latest);
      } catch (failure) {setError(errorMessage(failure));}
    },
  };
}

export function OperationFeedback({operation, fallback}: {operation: ReturnType<typeof useOperation>; fallback: string}) {
  const status = operation.status;
  return <div className="actions">
    <p role="status">{status?.cancelling ? "Cancelling at a safe stopping point…" : status?.stage || fallback}</p>
    {status?.cancellable && <button className="secondary" onClick={() => void operation.cancel()}>Cancel operation</button>}
    {operation.error && <p role="alert" className="notice error">{operation.error}</p>}
  </div>;
}
