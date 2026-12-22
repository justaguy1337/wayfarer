import { useEffect, useRef } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkTravelText from "../remarkTravelText";
import ActivityFeed from "./ActivityFeed";
import Composer from "./Composer";
import "./ChatPanel.css";

const markdownPlugins = [remarkGfm, remarkTravelText];
const markdownComponents = {
  table: ({ node: _node, ...props }) => (
    <div className="markdown-table"><table {...props} /></div>
  ),
};

function Bubble({ role, content, activities }) {
  const isUser = role === "user";
  return (
    <div className={`bubble-row ${isUser ? "user" : "assistant"}`}>
      <div className="bubble">
        {!isUser && <ActivityFeed items={activities} />}
        {isUser ? (
          <p className="bubble-text">{content}</p>
        ) : (
          <div className="bubble-text markdown">
            <ReactMarkdown remarkPlugins={markdownPlugins} components={markdownComponents}>{content}</ReactMarkdown>
          </div>
        )}
      </div>
    </div>
  );
}

export default function ChatPanel({ messages, pending, composer, view, pendingConfirm, onResolveConfirm }) {
  const scrollRef = useRef(null);

  useEffect(() => {
    scrollRef.current?.scrollTo(0, scrollRef.current.scrollHeight);
  }, [messages, pending?.text, pending?.activities?.length, pendingConfirm, view]);

  return (
    <section className="chat-panel" aria-label="Chat">
      <p className="sr-only" role="status">
        {!pending && messages.at(-1)?.role === "assistant" && "Wayfarer has replied"}
      </p>
      <div className="chat-scroll" ref={scrollRef} tabIndex={0} role="group" aria-label="Messages">
        {messages.map((m, i) => (
          <Bubble key={i} role={m.role} content={m.content} activities={m.activities} />
        ))}

        {pending && (
          <div className="bubble-row assistant">
            <div className="bubble pending">
              <ActivityFeed items={pending.activities} live={!pending.text} />
              {pending.text && (
                <div className="bubble-text markdown">
                  <ReactMarkdown remarkPlugins={markdownPlugins} components={markdownComponents}>{pending.text}</ReactMarkdown>
                </div>
              )}
            </div>
          </div>
        )}

        {pendingConfirm && (
          <div className="bubble-row assistant">
            <div className="confirm-banner" role="alert">
              <p>
                This sounds like a different trip{pendingConfirm.currentDestination ? ` from your current one to ${pendingConfirm.currentDestination}` : ""}.
                Start a new chat for it?
              </p>
              <div className="confirm-banner-actions">
                <button className="pill primary" onClick={() => onResolveConfirm(true)}>
                  Yes, new trip
                </button>
                <button className="pill" onClick={() => onResolveConfirm(false)}>
                  No, continue here
                </button>
              </div>
            </div>
          </div>
        )}
      </div>

      <Composer {...composer} autoFocus={!!pending} placeholder="Change a day or ask anything" />
    </section>
  );
}
