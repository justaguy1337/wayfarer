import { useEffect, useRef, useState } from "react";
import Login from "./components/Login";
import Sidebar from "./components/Sidebar";
import ChatPanel from "./components/ChatPanel";
import Plan from "./components/Plan";
import StartScreen from "./components/StartScreen";
import { BagIcon, ChatIcon, MapIcon } from "./components/icons";
import { api, followChat, streamChat } from "./api";
import "./App.css";

// The trip this tab is waiting on, so a refresh returns to it. A new tab still starts on a new trip.
const WAITING_KEY = "wayfarer-waiting";

export default function App() {
  const [sessions, setSessions] = useState([]);
  const [activeId, setActiveId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [itinerary, setItinerary] = useState(null);
  const [budget, setBudget] = useState(null);
  const [flightOptions, setFlightOptions] = useState(null);
  const [hotelOptions, setHotelOptions] = useState(null);
  const [pending, setPending] = useState(null);
  const [isStreaming, setIsStreaming] = useState(false);
  const [error, setError] = useState(null);
  const [signedOut, setSignedOut] = useState(false);
  const [isPublic, setIsPublic] = useState(false);
  const [pendingConfirm, setPendingConfirm] = useState(null);
  const [tripSummary, setTripSummary] = useState(null);
  const shellRef = useRef(null);
  // Which part narrow screens show. Wide screens show everything.
  const [view, setView] = useState("chat");
  const [planChanged, setPlanChanged] = useState(false);
  const revealTimer = useRef(null);
  const didInit = useRef(false);

  useEffect(() => {
    if (didInit.current) return;
    didInit.current = true;
    start();
    return () => clearInterval(revealTimer.current);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function attempt(action) {
    setError(null);
    try {
      await action();
    } catch (e) {
      if (e.status === 401) return setSignedOut(true);
      setError({ message: e.message, retry: () => attempt(action) });
    }
  }

  function start() {
    // Only changes a note in the sidebar, so a failure here can be ignored.
    api.health().then((h) => setIsPublic(h.public), () => {});
    return attempt(async () => {
      const list = await api.listSessions();
      setSessions(list);
      const waiting = sessionStorage.getItem(WAITING_KEY);
      if (list.some((s) => s.id === waiting)) await loadSession(waiting);
      else await openNewTrip();
    });
  }

  // The backend hands back an unused trip if there is one, so it may already be in the list.
  async function addNewTrip() {
    const created = await api.createSession("New trip");
    setSessions((s) => [created, ...s.filter((x) => x.id !== created.id)]);
    setActiveId(created.id);
    return created;
  }

  async function loadSession(id) {
    const detail = await api.getSession(id);
    setActiveId(id);
    setMessages(detail.messages.map((m) => ({ role: m.role, content: m.content })));
    setItinerary(detail.itinerary);
    setBudget(detail.budget);
    setFlightOptions(detail.flight_options);
    setHotelOptions(detail.hotel_options);
    setTripSummary(detail.trip_summary);
    setPending(null);
    setPendingConfirm(null);
    setPlanChanged(false);
    openView(detail.itinerary && !detail.running ? "plan" : "chat");

    const last = detail.messages.at(-1);
    if (detail.running) {
      // The message is only saved once Wayfarer has worked out which trip it belongs to.
      if (last?.role !== "user" || last.content !== detail.running) {
        setMessages((m) => [...m, { role: "user", content: detail.running }]);
      }
      listen(id, detail.running, (onEvent) => followChat(id, onEvent), { rejoins: true });
      return;
    }
    sessionStorage.removeItem(WAITING_KEY);
    if (last?.role === "user") {
      setError({ message: "This reply didn't finish.", retry: () => sendToAgent(id, last.content, false, true) });
    }
  }

  function openView(next) {
    setView(next);
    if (next === "plan") setPlanChanged(false);
  }

  async function openNewTrip() {
    await addNewTrip();
    setMessages([]);
    setItinerary(null);
    setBudget(null);
    setFlightOptions(null);
    setHotelOptions(null);
    setTripSummary(null);
    setPending(null);
    setPendingConfirm(null);
    setPlanChanged(false);
    openView("chat");
  }

  const handleCreate = () => attempt(openNewTrip);

  async function handleSelect(id) {
    if (id === activeId) return openView(itinerary ? "plan" : "chat");
    if (isStreaming) return;
    await attempt(() => loadSession(id));
    // On narrow screens the trip list closes, so move focus to what opened.
    setTimeout(() => {
      if (document.activeElement?.offsetParent) return;
      [...shellRef.current.querySelectorAll("main, .chat-scroll")].findLast((el) => el.offsetParent)?.focus();
    });
  }

  const handleRename = (id, title) => attempt(async () => {
    await api.renameSession(id, title);
    setSessions((s) => s.map((sess) => (sess.id === id ? { ...sess, title } : sess)));
  });

  async function handleDelete(id) {
    await attempt(async () => {
      await api.deleteSession(id);
      await attempt(() => showAfterDelete(id));
    });
  }

  async function showAfterDelete(id) {
    const remaining = sessions.filter((s) => s.id !== id);
    setSessions(remaining);
    if (id === activeId) {
      if (remaining.length > 0) {
        await loadSession(remaining[0].id);
      } else {
        const created = await api.createSession("New trip");
        setSessions([created]);
        await loadSession(created.id);
      }
    }
  }

  function revealText(fullText, activities, sessionId) {
    clearInterval(revealTimer.current);
    let i = 0;
    const step = Math.max(2, Math.ceil(fullText.length / 60));
    revealTimer.current = setInterval(() => {
      i += step;
      const slice = fullText.slice(0, i);
      setPending((p) => (p ? { ...p, text: slice } : p));
      if (i >= fullText.length) {
        clearInterval(revealTimer.current);
        setMessages((m) => [...m, { role: "assistant", content: fullText, activities }]);
        setPending(null);
        setIsStreaming(false);
        setSessions((s) => {
          const updated = s.find((x) => x.id === sessionId);
          if (!updated) return s;
          const rest = s.filter((x) => x.id !== sessionId);
          return [{ ...updated, updated_at: Date.now() / 1000 }, ...rest];
        });
      }
    }, 12);
  }

  function sendToAgent(sessionId, text, force, retry = false) {
    return listen(sessionId, text, (onEvent) => streamChat(sessionId, text, onEvent, { force, retry }), { force });
  }

  // Shows a reply as it arrives. `connect` either sends the message or rejoins a reply already under way.
  async function listen(sessionId, text, connect, { force = false, rejoins = false } = {}) {
    const resend = () => sendToAgent(sessionId, text, force, true);
    const fail = (message, retry = resend) => {
      setError({ message, retry });
      setPending(null);
      setIsStreaming(false);
    };
    sessionStorage.setItem(WAITING_KEY, sessionId);
    let activities = [];
    setError(null);
    setPending({ activities, text: "" });
    setIsStreaming(true);

    try {
      await connect((event) => {
        if (["token", "error", "confirm_new_trip"].includes(event.type)) sessionStorage.removeItem(WAITING_KEY);
        if (event.type === "tool_start") {
          activities = [...activities, { tool: event.tool, label: event.label, status: "running" }];
          const snapshot = activities;
          setPending((p) => p && { ...p, activities: snapshot });
        } else if (event.type === "tool_end") {
          const index = activities.findLastIndex((a) => a.tool === event.tool && a.status === "running");
          if (index !== -1) {
            const status = event.result?.error ? "failed" : "done";
            activities = activities.map((a, i) => i === index ? { ...a, status } : a);
            const snapshot = activities;
            setPending((p) => p && { ...p, activities: snapshot });
          }
        } else if (event.type === "session_title") {
          setSessions((current) => current.map((session) =>
            session.id === sessionId && session.title === "New trip" ? { ...session, title: event.title } : session
          ));
        } else if (event.type === "itinerary_update") {
          setItinerary(event.itinerary);
          setPlanChanged(true);
        } else if (event.type === "budget_update") {
          setBudget(event.budget);
        } else if (event.type === "flight_options") {
          setFlightOptions(event.options);
        } else if (event.type === "hotel_options") {
          setHotelOptions(event.options);
        } else if (event.type === "confirm_new_trip") {
          setPending(null);
          setIsStreaming(false);
          setPendingConfirm({ message: text, currentDestination: event.current_destination });
        } else if (event.type === "token") {
          revealText(event.content, activities, sessionId);
        } else if (event.type === "error") {
          fail(event.message);
        }
      });
    } catch (e) {
      const reopen = () => attempt(() => loadSession(sessionId));
      if (rejoins && e.status === 404) {
        setIsStreaming(false);
        return reopen(); // it finished just before we got there
      }
      fail(e.message, e.cutOff ? reopen : resend);
      if (e.status === 401) setSignedOut(true);
    }
  }

  async function handleSend(text) {
    if (!activeId || isStreaming) return;
    setMessages((m) => [...m, { role: "user", content: text }]);
    await sendToAgent(activeId, text, false);
  }

  async function resolveNewTripConfirm(startNew) {
    const { message } = pendingConfirm;
    setPendingConfirm(null);
    if (startNew) {
      await attempt(() => startTripWith(message));
    } else {
      await sendToAgent(activeId, message, true);
    }
  }

  async function startTripWith(message) {
    const created = await addNewTrip();
    setMessages([{ role: "user", content: message }]);
    setItinerary(null);
    setBudget(null);
    setFlightOptions(null);
    setHotelOptions(null);
    setTripSummary(null);
    setPlanChanged(false);
    await sendToAgent(created.id, message, false);
  }

  if (signedOut) {
    return <Login onDone={() => { setSignedOut(false); start(); }} />;
  }

  const isNewTrip = messages.length === 0 && !pending && !itinerary;
  const composer = {
    onSend: handleSend,
    disabled: isStreaming || !activeId || !!pendingConfirm,
    placeholderWhenDisabled: !activeId
      ? "Your trips haven't loaded yet…"
      : pendingConfirm ? "Please answer above first…" : "Wayfarer is working on it…",
  };
  const tabs = [
    { id: "trips", label: "Trips", Icon: BagIcon },
    { id: "chat", label: "Chat", Icon: ChatIcon },
    ...(isNewTrip ? [] : [{ id: "plan", label: "Plan", Icon: MapIcon }]),
  ];

  return (
    <div ref={shellRef} className={`app-shell${isNewTrip ? " is-new" : ""}`} data-view={view}>
      <Sidebar
        sessions={sessions}
        activeId={activeId}
        onSelect={handleSelect}
        onCreate={handleCreate}
        busy={isStreaming}
        onRename={handleRename}
        onDelete={handleDelete}
        isPublic={isPublic}
      />
      {isNewTrip ? (
        <StartScreen key={activeId} composer={composer} />
      ) : (
        <>
          <ChatPanel
            messages={messages}
            pending={pending}
            composer={composer}
            view={view}
            pendingConfirm={pendingConfirm}
            onResolveConfirm={resolveNewTripConfirm}
          />
          <Plan
            key={activeId}
            itinerary={itinerary}
            budget={budget}
            flightOptions={flightOptions}
            hotelOptions={hotelOptions}
            tripSummary={tripSummary}
          />
        </>
      )}
      <nav className="view-tabs" aria-label="Sections">
        {tabs.map(({ id, label, Icon }) => (
          <button key={id} className={`tab-${id}`} aria-current={view === id ? "page" : undefined} onClick={() => openView(id)}>
            <Icon width={20} height={20} />
            {label}
            {id === "plan" && planChanged && view !== "plan" && <span className="tab-dot"><span>updated</span></span>}
          </button>
        ))}
      </nav>
      {error && (
        <div className="error-toast" role="alert">
          <span>{error.message}</span>
          <button className="pill" onClick={error.retry}>Try again</button>
          <button className="pill" onClick={() => setError(null)}>Dismiss</button>
        </div>
      )}
    </div>
  );
}
