import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";

const statusMessages = {
  connecting: "Checking the local server…",
  ready: "Local server connected",
  unavailable: "Local server unavailable. Reload after restarting the app.",
};

function App() {
  const [status, setStatus] = useState<keyof typeof statusMessages>("connecting");

  useEffect(() => {
    const session = document.querySelector<HTMLMetaElement>('meta[name="contact-manager-session"]');
    if (!session) {
      setStatus("unavailable");
      return;
    }

    const controller = new AbortController();
    fetch("/api/status", {
      headers: { "X-Contact-Session": session.content },
      mode: "same-origin",
      signal: controller.signal,
    })
      .then(async (response) => {
        if (!response.ok) throw new Error("The local server rejected the status request.");
        const result: unknown = await response.json();
        const ready = typeof result === "object" && result !== null
          && "status" in result && result.status === "ready";
        setStatus(ready ? "ready" : "unavailable");
      })
      .catch(() => {
        if (!controller.signal.aborted) setStatus("unavailable");
      });

    return () => controller.abort();
  }, []);

  return (
    <main>
      <h1>Contact Manager</h1>
      <section aria-labelledby="status-title">
        <h2 id="status-title">Connection status</h2>
        <p role="status" data-status={status}>{statusMessages[status]}</p>
      </section>
    </main>
  );
}

const root = document.getElementById("root");
if (root) createRoot(root).render(<App />);
