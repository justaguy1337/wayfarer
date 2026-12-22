import { useRef, useState } from "react";
import { SendIcon } from "./icons";
import "./Composer.css";

export default function Composer({ onSend, disabled, placeholder, placeholderWhenDisabled, autoFocus, ideas = [] }) {
  const [value, setValue] = useState("");
  const taRef = useRef(null);

  const submit = () => {
    const text = value.trim();
    if (!text || disabled) return;
    onSend(text);
    setValue("");
    if (taRef.current) taRef.current.style.height = "auto";
  };

  const handleKeyDown = (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  };

  const autoGrow = (e) => {
    setValue(e.target.value);
    e.target.style.height = "auto";
    e.target.style.height = Math.min(e.target.scrollHeight, 160) + "px";
  };

  return (
    <>
      <div className="composer">
        <textarea
          ref={taRef}
          value={value}
          onChange={autoGrow}
          onKeyDown={handleKeyDown}
          aria-label="Message to Wayfarer"
          placeholder={disabled ? placeholderWhenDisabled : placeholder}
          rows={1}
          maxLength={4000}
          autoFocus={autoFocus}
          readOnly={disabled} // keeps the cursor here while Wayfarer works
        />
        <button className="composer-send" onClick={submit} disabled={disabled} aria-label="Send">
          <SendIcon width={17} height={17} />
        </button>
      </div>
      {ideas.length > 0 && (
        <div className="composer-ideas">
          {ideas.map((idea) => (
            <button
              key={idea}
              className="pill"
              disabled={disabled}
              onClick={() => {
                setValue(idea);
                taRef.current?.focus();
              }}
            >
              {idea}
            </button>
          ))}
        </div>
      )}
    </>
  );
}
