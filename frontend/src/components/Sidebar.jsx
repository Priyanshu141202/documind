import { useRef, useState } from "react";
import { api } from "../api.js";

function describe(doc) {
  if (doc.status === "failed") return doc.error || "Processing failed";
  if (doc.status !== "ready") return doc.stage;
  const type = doc.kind === "pdf" ? `PDF${doc.page_count ? `, ${doc.page_count} pages` : ""}` : "Codebase";
  return doc.error ? `${type}. ${doc.error}` : type;
}

export default function Sidebar({ user, docs, usage, selectedId, onSelect, onUploaded, onDeleted, onLogout }) {
  const fileInput = useRef(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");

  async function upload(file) {
    if (!file) return;
    setError("");
    setUploading(true);
    try {
      onUploaded(await api.uploadDocument(file));
    } catch (err) {
      setError(err.message);
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  async function remove(doc) {
    if (!window.confirm(`Delete "${doc.filename}" and everything indexed from it?`)) return;
    try {
      await api.deleteDocument(doc.id);
      onDeleted(doc.id);
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <aside className="sidebar">
      <h1 className="brand">DocuMind</h1>

      <input
        ref={fileInput}
        type="file"
        accept=".pdf,.zip"
        hidden
        onChange={(e) => upload(e.target.files[0])}
      />
      <button
        className="primary"
        disabled={uploading}
        onClick={() => fileInput.current.click()}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          upload(e.dataTransfer.files[0]);
        }}
      >
        {uploading ? "Uploading..." : "Add a PDF or project .zip"}
      </button>
      {error && <p className="error" role="alert">{error}</p>}

      <ul className="doc-list">
        {docs.length === 0 && <li className="muted small">Nothing here yet. Add a PDF or a zipped Python project to begin.</li>}
        {docs.map((doc) => (
          <li key={doc.id} className={doc.id === selectedId ? "doc active" : "doc"}>
            <button className="doc-main" onClick={() => onSelect(doc.id)}>
              <span className="doc-name">{doc.filename}</span>
              <span className={doc.status === "failed" ? "doc-meta error" : "doc-meta"}>{describe(doc)}</span>
              {(doc.status === "pending" || doc.status === "processing") && (
                <span className="bar" aria-label={`${doc.progress}% processed`}>
                  <span style={{ width: `${doc.progress}%` }} />
                </span>
              )}
            </button>
            <button className="icon-btn" onClick={() => remove(doc)} aria-label={`Delete ${doc.filename}`}>
              Delete
            </button>
          </li>
        ))}
      </ul>

      <footer className="sidebar-foot">
        {usage && usage.requests > 0 && (
          <p className="small muted">
            {usage.requests} AI requests, {(usage.input_tokens + usage.output_tokens).toLocaleString()} tokens, about $
            {usage.cost_usd.toFixed(4)}
          </p>
        )}
        <p className="small">{user.email}</p>
        <button className="link" onClick={onLogout}>Log out</button>
      </footer>
    </aside>
  );
}
