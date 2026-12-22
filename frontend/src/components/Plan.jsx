import { useRef, useState } from "react";
import BudgetMeter from "./BudgetMeter";
import BudgetTrendChart from "./BudgetTrendChart";
import DayStage from "./DayStage";
import PlanNotices from "./PlanNotices";
import RecommendedOptions from "./RecommendedOptions";
import TravelSummary from "./TravelSummary";
import { AlertIcon } from "./icons";
import { formatDate, formatRange } from "../dates";
import { dayNote } from "../dayNote";
import "./Plan.css";

const PACE = { relaxed: "relaxed ", packed: "packed " };

export default function Plan({ itinerary, budget, flightOptions, hotelOptions, tripSummary }) {
  const [chosen, setChosen] = useState(0);
  const topRef = useRef(null);

  if (!itinerary?.days?.length) {
    return (
      <main className="plan plan-empty" tabIndex={-1}>
        <div className="stage">
          <div className="stage-note on-stage">
            <h2>Your plan will appear here</h2>
            <p>As we chat, this fills with a map, each day's stops, your budget, and anything you should check before booking.</p>
          </div>
        </div>
      </main>
    );
  }

  const { days, destination, start_date, end_date, pace, flight, hotel, unscheduled_places: unscheduled } = itinerary;
  const selected = Math.min(chosen, days.length - 1);

  const openDay = (index) => {
    setChosen(index);
    topRef.current?.scrollIntoView({ block: "start" });
  };

  return (
    <main className="plan" tabIndex={-1}>
      <header className="plan-head" ref={topRef}>
        <h1>
          {destination.split(",")[0]},{" "}
          <span>{days.length} {PACE[pace] ?? ""}{days.length === 1 ? "day" : "days"}</span>
        </h1>
        <p>{formatRange(start_date, end_date)}{destination.includes(",") && `, ${destination}`}</p>
      </header>

      <DayStage days={days} selected={selected} onSelect={setChosen} />

      <div className="plan-cols">
        <div className="plan-stack">
          {budget && (
            <BudgetMeter
              budget={budget}
              flights={[flight, ...(flightOptions ?? [])]}
              hotels={[hotel, ...(hotelOptions ?? [])]}
            />
          )}
          {budget && <BudgetTrendChart budget={budget} numDays={days.length} />}
        </div>
        <div className="plan-stack">
          <TravelSummary flight={flight} hotel={hotel} />
          <PlanNotices itinerary={itinerary} />
          <RecommendedOptions flights={flightOptions} hotels={hotelOptions} />
        </div>
      </div>

      <section className="card">
        <h2>Every day</h2>
        <ul className="every-day">
          {days.map((day, i) => (
            <li key={day.day_number}>
              <button onClick={() => openDay(i)} aria-current={i === selected || undefined}>
                <span className="every-day-date">{formatDate(day.date, { weekday: "short", day: "numeric", month: "short" })}</span>
                <span>{day.activities.map((a) => a.name).join(", ") || dayNote(day)}</span>
                {day.activities.some((a) => a.hours_warning || a.weather_warning) && (
                  <span className="every-day-warning"><AlertIcon width={14} height={14} />Check</span>
                )}
              </button>
            </li>
          ))}
        </ul>
      </section>

      {unscheduled?.length > 0 && (
        <section className="card">
          <h2>Not yet scheduled</h2>
          <p className="unscheduled">{unscheduled.map((p) => p.name).filter(Boolean).join(", ")}</p>
        </section>
      )}

      {tripSummary && (
        <details className="card">
          <summary>Trip summary</summary>
          <p className="trip-summary">{tripSummary}</p>
        </details>
      )}
    </main>
  );
}
