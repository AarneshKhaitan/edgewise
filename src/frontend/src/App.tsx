import { useEffect, useState } from "react";
import { fetchHealth, fetchReady, type Health, type Ready } from "./api/health";
import { HealthView } from "./HealthView";

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [ready, setReady] = useState<Ready | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const load = () =>
      Promise.all([fetchHealth(), fetchReady()])
        .then(([h, r]) => {
          setHealth(h);
          setReady(r);
          setError(null);
        })
        .catch(() => setError("The API is not reachable"));
    load();
    const id = setInterval(load, 5000);
    return () => clearInterval(id);
  }, []);

  return (
    <main>
      <h1>EDGEWISE</h1>
      {error && <p role="alert">{error}</p>}
      {health && ready && <HealthView health={health} ready={ready} />}
    </main>
  );
}
