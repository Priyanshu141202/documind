import { useEffect, useRef, useState } from "react";
import { streamAnswer } from "../api.js";

const ROUTE_LABEL = {
  specific: "Looked up specific passages",
  broad: "Answered from section summaries",
};

function suggestions(doc) {
  return doc.kind === "code"
    ? ["What is the architecture of this project?", "Which API routes does it expose?", "What database models are defined?"]
    : ["Summarize this document", "What are the main topics?", "What does it say about the key terms?"];
}

function sourceLabel(src) {
  if (src.page) return `Page ${src.page}${src.section ? `, ${src.section}` : ""}`;
  return src.section || "Document";
}

/** Turns "...as shown [2]." into text with clickable citation pills. */
function AnswerText({ text, onCite }) {
  const parts = text.split(/(\[\d+\])/g);
  return (
    <p className="answer-text">
      {parts.map((part, i) => {
        const match = part.match(/^\[(\d+)\]$/);
        if (!match) return <span key={i}>{part}</span>;
        return (
          <button key={i} className="cite" onClick={() => onCite(Number(match[1]))} aria-label={`Show source ${match[1]}`}>
            {match[1]}
          </button>
        );
      })}
    </p>
  );
}

function Message({ msg }) {
  const [active, setActive] = useState(null);

  if (msg.role === "user") return <div className="msg user">{msg.text}</div>;

  function showSource(n) {
    setActive(n);
    document.getElementById(`src-${msg.id}-${n}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  return (
    <div className="msg assistant">
      {msg.route && <p className="route small muted">{ROUTE_LABEL[msg.route]}</p>}
      {msg.text ? <AnswerText text={msg.text} onCite={showSource} /> : !msg.error && <p className="muted">Reading the document...</p>}
      {msg.streaming && msg.text && <span className="caret" aria-hidden="true" />}
      {msg.error && <p className="error" role="alert">{msg.error}</p>}

      {msg.sources?.length > 0 && (
        <details className="sources" open={!msg.streaming}>
          <summary>{msg.sources.length} sources</summary>
          <ol>
            {msg.sources.map((src) => (
              <li key={src.n} id={`src-${msg.id}-${src.n}`} className={active === src.n ? "source hit" : "source"}>
                <span className="source-num">{src.n}</span>
                <div>
                  <p className="source-label">{sourceLabel(src)}</p>
                  <p className="source-snippet">{src.snippet}...</p>
                </div>
              </li>
            ))}
          </ol>
        </details>
      )}

      {msg.usage && (
        <p className="small muted">
          {msg.usage.input_tokens.toLocaleString()} tokens in, {msg.usage.output_tokens.toLocaleString()} out, about $
          {msg.usage.cost_usd.toFixed(5)}
        </p>
      )}
    </div>
  );
}

export default function Chat({ doc, onAnswered }) {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const abortRef = useRef(null);
  const endRef = useRef(null);

  useEffect(() => () => abortRef.current?.abort(), []);
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  if (!doc) {
    return (
      <div className="empty">
        <h2>Pick a document</h2>
        <p className="muted">Choose one from the list, or add a PDF or a zipped Python project. You can then ask it anything.</p>
      </div>
    );
  }

  if (doc.status !== "ready") {
    return (
      <div className="empty">
        <h2>{doc.status === "failed" ? "This document could not be processed" : "Getting your document ready"}</h2>
        <p className={doc.status === "failed" ? "error" : "muted"}>
          {doc.status === "failed" ? doc.error : `${doc.stage}... ${doc.progress}%`}
        </p>
      </div>
    );
  }

  function patchLast(patch) {
    setMessages((all) => all.map((m, i) => (i === all.length - 1 ? { ...m, ...patch } : m)));
  }

  async function ask(question) {
    const text = question.trim();
    if (!text || busy) return;
    setInput("");
    setBusy(true);

    const id = Date.now();
    setMessages((all) => [
      ...all,
      { id, role: "user", text },
      { id: id + 1, role: "assistant", text: "", streaming: true },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;
    let answer = "";
    try {
      await streamAnswer(
        doc.id,
        text,
        (event, data) => {
          if (event === "route") patchLast({ route: data.route });
          else if (event === "sources") patchLast({ sources: data });
          else if (event === "token") {
            answer += data.text;
            patchLast({ text: answer });
          } else if (event === "done") patchLast({ usage: data.usage, streaming: false });
          else if (event === "error") patchLast({ error: data.message, streaming: false });
        },
        controller.signal
      );
    } catch (err) {
      if (err.name !== "AbortError") patchLast({ error: err.message, streaming: false });
    } finally {
      patchLast({ streaming: false });
      setBusy(false);
      onAnswered();
    }
  }

  return (
    <div className="chat">
      <header className="chat-head">
        <h2>{doc.filename}</h2>
      </header>

      <div className="thread">
        {messages.length === 0 && (
          <div className="intro">
            {doc.summary && (
              <>
                <h3>About this {doc.kind === "code" ? "project" : "document"}</h3>
                <p className="summary">{doc.summary}</p>
              </>
            )}
            <div className="suggestions">
              {suggestions(doc).map((s) => (
                <button key={s} onClick={() => ask(s)}>{s}</button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m) => (
          <Message key={m.id} msg={m} />
        ))}
        <div ref={endRef} />
      </div>

      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault();
          ask(input);
        }}
      >
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask about this document..."
          maxLength={2000}
          aria-label="Your question"
        />
        <button className="primary" disabled={busy || input.trim().length < 3}>
          {busy ? "Answering..." : "Ask"}
        </button>
      </form>
    </div>
  );
}
