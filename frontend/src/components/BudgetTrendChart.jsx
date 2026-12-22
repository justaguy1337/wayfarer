import { useState } from "react";
import { formatMoney } from "../formatMoney";

export default function BudgetTrendChart({ budget, numDays }) {
  const [active, setActive] = useState(null);
  const fmt = (amount) => formatMoney(Math.round(amount), budget.currency || "INR");
  const b = budget.breakdown;
  const upfront = (b.flights || 0) + (b.hotels || 0);
  const perDay = ((b.food || 0) + (b.transport || 0) + (b.activities || 0) + (b.miscellaneous || 0)) / numDays;
  const ceiling = budget.total_budget || 0;
  const max = Math.max(upfront + perDay * numDays, ceiling);
  if (!max) return null;

  const height = (value) => `${(value / max) * 100}%`;
  const day = active ?? numDays;

  return (
    <section className="card">
      <div className="card-head">
        <h2>Spend over the trip</h2>
        <span className="muted" aria-live="polite">
          {day === 0 ? "Before you go" : `By day ${day}`}: {fmt(upfront + perDay * day)}
        </span>
      </div>
      <div className="spend-chart" onMouseLeave={() => setActive(null)}>
        {ceiling > 0 && <div className="spend-ceiling" style={{ bottom: height(ceiling) }}><span>Budget</span></div>}
        {Array.from({ length: numDays + 1 }, (_, i) => (
          <div key={i} className={`spend-bar${active === i ? " active" : ""}`} onMouseEnter={() => setActive(i)} onClick={() => setActive(i)}>
            <span style={{ height: height(perDay * i), background: "var(--food)" }} />
            <span style={{ height: height(upfront), background: "var(--flights)" }} />
          </div>
        ))}
      </div>
      <div className="spend-key">
        <span><i style={{ background: "var(--flights)" }} />Flights and hotels</span>
        <span><i style={{ background: "var(--food)" }} />Daily spending</span>
      </div>
    </section>
  );
}
