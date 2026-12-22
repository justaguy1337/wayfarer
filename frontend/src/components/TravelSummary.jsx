import { flightPriceLabel, formatMoney, isTestData } from "../formatMoney";
import { formatLeg } from "../dates";

function CardLink({ href, children }) {
  if (!/^https?:\/\//i.test(href ?? "")) return null;
  return <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>;
}

function stopsLabel(stops) {
  if (stops == null) return null;
  return stops === 0 ? "Nonstop" : `${stops} ${stops === 1 ? "stop" : "stops"}`;
}

function FlightCard({ flight }) {
  const [out, back] = flight.itineraries ?? [];
  const first = out?.segments?.[0];
  const route = [flight.origin ?? first?.from, flight.destination ?? out?.segments?.at(-1)?.to].filter(Boolean).join(" to ");
  const carrier = [flight.carrier ?? flight.airline ?? first?.carrier, flight.flight_number].filter(Boolean).join(" ");
  const typed = [flight.departure_time ?? flight.departure, flight.arrival_time ?? flight.arrival].filter(Boolean).join(" – ");
  const outbound = formatLeg(out) ?? typed;
  const inbound = formatLeg(back);
  const details = [carrier, stopsLabel(flight.stops ?? out?.stops), flight.duration].filter(Boolean).join(", ");

  return (
    <section className="card">
      <div className="card-head">
        <h2>{route || "Flight"}</h2>
        {isTestData(flight) && <span className="tag warn">Test data</span>}
      </div>
      <p className="card-meta">
        {details && <span>{details}</span>}
        {outbound && <span>{inbound ? `Out ${outbound}` : outbound}</span>}
        {inbound && <span>Back {inbound}</span>}
      </p>
      <div className="card-foot">
        <span className="amount" title={flight.conversion_unavailable ? "Exchange rate unavailable. Showing the quoted currency." : undefined}>
          {flightPriceLabel(flight)}
        </span>
        <CardLink href={flight.redirect_url}>Search Google Flights</CardLink>
      </div>
      {isTestData(flight) && <p className="card-note">Not a real fare. Check a live price before booking.</p>}
    </section>
  );
}

function HotelCard({ hotel }) {
  const price = hotel.price ?? hotel.rate ?? hotel.per_night;
  return (
    <section className="card">
      <div className="card-head">
        <h2>{hotel.name || "Hotel"}</h2>
        {isTestData(hotel) && <span className="tag warn">Test data</span>}
      </div>
      <p className="card-meta">
        {(hotel.rating ?? hotel.stars) != null && <span>Rated {hotel.rating ?? `${hotel.stars} stars`}</span>}
        {hotel.address && <span>{hotel.address}</span>}
      </p>
      <div className="card-foot">
        <span className="amount">{formatMoney(price, hotel.currency)}</span>
        <CardLink href={hotel.redirect_url || hotel.source_url}>View hotel</CardLink>
      </div>
      {isTestData(hotel) && <p className="card-note">Not a real rate. Check a live price before booking.</p>}
    </section>
  );
}

export default function TravelSummary({ flight, hotel }) {
  return (
    <>
      {flight && <FlightCard flight={flight} />}
      {hotel && <HotelCard hotel={hotel} />}
    </>
  );
}
