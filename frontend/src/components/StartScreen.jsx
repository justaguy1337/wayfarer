import Composer from "./Composer";
import Stops from "./Stops";
import "./StartScreen.css";

const IDEAS = [
  "A long weekend in Goa for two",
  "10 days in Japan with kids",
  "A relaxed honeymoon in the Maldives",
];

const EXAMPLE = [
  { name: "Book Museum", start_time: "09:00", end_time: "11:00", category: "museum" },
  { name: "Amusement Palace", start_time: "11:15", end_time: "13:15", category: "museum" },
  { name: "Patriarch's Palace", start_time: "13:30", end_time: "15:30", category: "museum" },
];

export default function StartScreen({ composer }) {
  return (
    <main className="start" tabIndex={-1}>
      <div className="start-main">
        <h1>
          Where to, <span>next?</span>
        </h1>
        <p>
          Tell me your destination, dates, budget and what you like. I'll research flights, hotels, weather and
          places, then build a day-by-day plan with you.
        </p>
        <Composer {...composer} placeholder="Plan a 7-day Japan trip from Bengaluru in November" ideas={IDEAS} />
      </div>
      <div className="start-stage">
        <div className="start-example on-stage">
          <div className="card-head">
            <h2>A day in Moscow</h2>
            <span className="tag">Example</span>
          </div>
          <Stops activities={EXAMPLE} />
        </div>
      </div>
    </main>
  );
}
