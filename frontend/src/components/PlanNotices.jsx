import { AlertIcon } from "./icons";

export default function PlanNotices({ itinerary }) {
  const notices = [
    ...(itinerary.schedule_note ? [{ id: "schedule", text: itinerary.schedule_note }] : []),
    ...(itinerary.notices ?? []),
  ];
  if (notices.length === 0) return null;

  return (
    <section className="card">
      <h2>Needs checking</h2>
      <ul className="notices">
        {notices.map((notice) => (
          <li key={notice.id}>
            <AlertIcon width={16} height={16} aria-hidden="true" />
            <span>
              {notice.text}
              {notice.url && (
                <>
                  {" "}
                  <a href={notice.url} target="_blank" rel="noopener noreferrer">{notice.label}</a>
                </>
              )}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
