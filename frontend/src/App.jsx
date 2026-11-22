import { useCallback, useEffect, useState } from "react";
import { api, getToken, setToken } from "./api.js";
import Auth from "./components/Auth.jsx";
import Sidebar from "./components/Sidebar.jsx";
import Chat from "./components/Chat.jsx";

export default function App() {
  const [user, setUser] = useState(null);
  const [checking, setChecking] = useState(Boolean(getToken()));
  const [docs, setDocs] = useState([]);
  const [selectedId, setSelectedId] = useState(null);
  const [usage, setUsage] = useState(null);

  // Restore the session if a token is stored
  useEffect(() => {
    if (!getToken()) return;
    api.me().then(setUser).catch(() => setToken(null)).finally(() => setChecking(false));
  }, []);

  const refreshDocs = useCallback(async () => {
    try {
      setDocs(await api.listDocuments());
    } catch {
      /* a failed poll is not worth an error message */
    }
  }, []);

  const refreshUsage = useCallback(async () => {
    try {
      setUsage(await api.usage());
    } catch {
      /* ignore */
    }
  }, []);

  useEffect(() => {
    if (user) {
      refreshDocs();
      refreshUsage();
    }
  }, [user, refreshDocs, refreshUsage]);

  // Poll every 2 seconds while a document is still being processed by the worker
  const busy = docs.some((d) => d.status === "pending" || d.status === "processing");
  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(refreshDocs, 2000);
    return () => clearInterval(timer);
  }, [busy, refreshDocs]);

  function logout() {
    setToken(null);
    setUser(null);
    setDocs([]);
    setSelectedId(null);
    setUsage(null);
  }

  if (checking) return null;
  if (!user) return <Auth onLoggedIn={setUser} />;

  const selected = docs.find((d) => d.id === selectedId) || null;

  return (
    <div className="shell">
      <Sidebar
        user={user}
        docs={docs}
        usage={usage}
        selectedId={selectedId}
        onSelect={setSelectedId}
        onUploaded={(doc) => {
          refreshDocs();
          setSelectedId(doc.id);
        }}
        onDeleted={(id) => {
          if (id === selectedId) setSelectedId(null);
          refreshDocs();
        }}
        onLogout={logout}
      />
      <main className="main">
        <Chat key={selected?.id ?? "none"} doc={selected} onAnswered={refreshUsage} />
      </main>
    </div>
  );
}
