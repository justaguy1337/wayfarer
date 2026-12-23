import { useState } from "react";
import { PlaneIcon, PlusIcon, TrashIcon, PencilIcon } from "./icons";
import ThemeToggle from "./ThemeToggle";
import "./Sidebar.css";

function relativeTime(ts) {
  const diff = Date.now() / 1000 - ts;
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  return `${Math.floor(diff / 86400)}d ago`;
}

export default function Sidebar({ sessions, activeId, onSelect, onCreate, busy, onRename, onDelete, isPublic }) {
  const [editingId, setEditingId] = useState(null);
  const [editValue, setEditValue] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState(null);

  const startEdit = (s) => {
    setEditingId(s.id);
    setEditValue(s.title);
  };

  const commitEdit = () => {
    if (editValue.trim()) onRename(editingId, editValue.trim());
    setEditingId(null);
  };

  return (
    <aside className="sidebar" aria-label="Your trips">
      <div className="sidebar-brand">
        <PlaneIcon width={20} height={20} />
        <span>Wayfarer</span>
        <ThemeToggle />
      </div>

      <button className="pill" onClick={onCreate} disabled={busy}>
        <PlusIcon width={16} height={16} aria-hidden="true" />
        New trip
      </button>

      <ul className="trip-list">
        {sessions.length === 0 && <li className="trip-empty">Your trips haven't loaded yet.</li>}
        {sessions.map((s) => (
          <li key={s.id} className={`trip${s.id === activeId ? " active" : ""}`}>
            {editingId === s.id ? (
              <input
                autoFocus
                aria-label="Trip name"
                maxLength={200}
                value={editValue}
                onChange={(e) => setEditValue(e.target.value)}
                onBlur={commitEdit}
                onKeyDown={(e) => {
                  if (e.key === "Enter") commitEdit();
                  if (e.key === "Escape") setEditingId(null);
                }}
              />
            ) : confirmDeleteId === s.id ? (
              <div className="trip-confirm">
                <span>Delete this trip?</span>
                <button
                  className="pill danger"
                  onClick={() => {
                    onDelete(s.id);
                    setConfirmDeleteId(null);
                  }}
                >
                  Delete
                </button>
                <button className="pill" autoFocus onClick={() => setConfirmDeleteId(null)}>Keep</button>
              </div>
            ) : (
              <>
                <button
                  className="trip-open"
                  onClick={() => onSelect(s.id)}
                  aria-current={s.id === activeId || undefined}
                  disabled={busy && s.id !== activeId}
                >
                  <span className="trip-title">{s.title}</span>
                  <span className="trip-time">{relativeTime(s.updated_at)}</span>
                </button>
                <span className="trip-actions">
                  <button className="icon-btn" aria-label={`Rename ${s.title}`} title="Rename" onClick={() => startEdit(s)}>
                    <PencilIcon width={14} height={14} />
                  </button>
                  <button
                    className="icon-btn"
                    aria-label={`Delete ${s.title}`}
                    title="Delete"
                    disabled={busy && s.id === activeId}
                    onClick={() => setConfirmDeleteId(s.id)}
                  >
                    <TrashIcon width={14} height={14} />
                  </button>
                </span>
              </>
            )}
          </li>
        ))}
      </ul>

      <p className="sidebar-footer">
        {isPublic
          ? "Only this browser can open your trips. Clearing its cookies removes your access to them."
          : import.meta.env.DEV ? "Trips are saved on this computer." : "Trips are shared with everyone who can open this app."}
      </p>
    </aside>
  );
}
