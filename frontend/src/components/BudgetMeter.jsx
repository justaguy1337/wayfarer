import { formatMoney, usesTestPrice } from "../formatMoney";

const CATEGORIES = {
  flights: { label: "Flights", color: "var(--flights)" },
  hotels: { label: "Hotels", color: "var(--hotels)" },
  food: { label: "Food", color: "var(--food)" },
  transport: { label: "Transport", color: "var(--transport)" },
  activities: { label: "Activities", color: "var(--activities)" },
  miscellaneous: { label: "Misc", color: "var(--misc)" },
};

export default function BudgetMeter({ budget, flights = [], hotels = [] }) {
  const { breakdown, total_spend, total_budget, over_budget, percent_used } = budget;
  const fmt = (amount) => formatMoney(amount, budget.currency || "INR");
  const entries = Object.entries(breakdown).filter(([, v]) => v > 0);
  const testPrices = Object.entries({ flights, hotels })
    .filter(([key, items]) => usesTestPrice(breakdown[key], items))
    .map(([key]) => key);
  const max = Math.max(total_budget || 0, total_spend) || 1;

  return (
    <section className="card">
      <div className="card-head">
        <h2>Budget</h2>
        {total_budget > 0 && <span className="muted">of {fmt(total_budget)}</span>}
      </div>
      <div className="card-head">
        <span className="amount">{fmt(total_spend)}</span>
        {percent_used != null && <span className={`tag${over_budget ? " danger" : ""}`}>{percent_used}% used</span>}
      </div>

      <div className="budget-bar" aria-hidden="true">
        {entries.map(([key, value]) => (
          <span key={key} style={{ width: `${(value / max) * 100}%`, background: CATEGORIES[key]?.color }} />
        ))}
      </div>

      <ul className="budget-lines">
        {entries.map(([key, value]) => (
          <li key={key}>
            <i style={{ background: CATEGORIES[key]?.color }} />
            {CATEGORIES[key]?.label ?? key}
            {budget.estimated?.includes(key) && <span className="tag warn">Estimated</span>}
            {testPrices.includes(key) && <span className="tag warn">Test price</span>}
            <b>{fmt(value)}</b>
          </li>
        ))}
      </ul>

      {over_budget && <p className="card-note over">Over budget by {fmt(Math.abs(budget.difference))}. Ask me what to trim.</p>}
      {testPrices.length > 0 && <p className="card-note">Includes test prices, so the real total will differ.</p>}
    </section>
  );
}
