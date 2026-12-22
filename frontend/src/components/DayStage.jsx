import { useEffect, useRef } from "react";
import Stops from "./Stops";
import TripMap from "./TripMap";
import { CloudRainIcon, SunIcon } from "./icons";
import { formatDate } from "../dates";
import { dayNote } from "../dayNote";

function Weather({ weather }) {
  const temperature = weather?.temperature_max ?? weather?.temperature_min;
  if (!weather?.forecast_available || temperature == null) return null;
  const condition = weather.condition || "";
  const Icon = condition.toLowerCase().includes("rain") ? CloudRainIcon : SunIcon;
  return (
    <span className="day-weather">
      <Icon width={15} height={15} aria-hidden="true" />
      {Math.round(temperature)}° {condition}
    </span>
  );
}

export default function DayStage({ days, selected, onSelect }) {
  const stripRef = useRef(null);
  const day = days[selected];

  useEffect(() => {
    const strip = stripRef.current;
    const button = strip.children[selected];
    strip.scrollTo({ left: button.offsetLeft - (strip.clientWidth - button.clientWidth) / 2 });
  }, [selected]);

  return (
    <section className="stage" aria-label="Day by day">
      <div className="board on-stage">
        <TripMap days={days} selected={selected} onSelect={onSelect} />
        <div className="day-detail" aria-live="polite">
          <h2>Day {day.day_number}</h2>
          <p className="day-date">
            {formatDate(day.date, { weekday: "short", day: "numeric", month: "long" })}
            <Weather weather={day.weather} />
          </p>
          {day.activities.length > 0 ? (
            <Stops activities={day.activities} />
          ) : (
            <p className="day-note">
              {dayNote(day)}.{day.travel_day && " There's no time for activities around your flight."}
            </p>
          )}
        </div>
      </div>
      <div className="day-strip" ref={stripRef}>
        {days.map((d, i) => (
          <button key={d.day_number} aria-pressed={i === selected} aria-label={`Day ${d.day_number}, ${formatDate(d.date, { weekday: "long", day: "numeric", month: "long" })}`} onClick={() => onSelect(i)}>
            <small>{formatDate(d.date, { weekday: "short" })}</small>
            {formatDate(d.date, { day: "numeric" })}
          </button>
        ))}
      </div>
    </section>
  );
}
