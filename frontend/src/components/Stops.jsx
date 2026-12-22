import { AlertIcon } from "./icons";
import "./Stops.css";

export default function Stops({ activities }) {
  return (
    <ol className="stops">
      {activities.map((a, i) => {
        const time = [a.start_time, a.end_time].filter(Boolean).join(" – ");
        return (
          <li key={a.place_id || i}>
            <span className="stop-number">{i + 1}</span>
            <div>
              <span className="stop-name">{a.name}</span>
              <span className="stop-meta">{[time, a.category].filter(Boolean).join(", ")}</span>
              {[a.hours_warning, a.weather_warning].filter(Boolean).map((warning) => (
                <span className="stop-warning" key={warning}>
                  <AlertIcon width={14} height={14} />
                  {warning}
                </span>
              ))}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
