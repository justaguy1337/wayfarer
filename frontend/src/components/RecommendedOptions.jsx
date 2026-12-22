import { flightPriceLabel, formatMoney, isTestData } from "../formatMoney";
import { formatLeg } from "../dates";

function Option({ href, title, meta, price, priceNote, test }) {
  const Row = href ? "a" : "div";
  return (
    <li>
      <Row className="option" {...(href && { href, target: "_blank", rel: "noopener noreferrer" })}>
        <span>
          <span className="option-title">{title}</span>
          <span className="option-meta">{meta}</span>
        </span>
        <span className="option-side">
          <span title={priceNote}>{price}</span>
          {test && <span className="tag warn">Test data</span>}
        </span>
      </Row>
    </li>
  );
}

function flightOption(flight) {
  const [leg] = flight.itineraries ?? [];
  const first = leg?.segments?.[0];
  const stops = leg?.stops;
  return {
    href: flight.redirect_url,
    title: first ? `${first.from} to ${leg.segments.at(-1).to}` : "Flight option",
    meta: [
      first?.carrier,
      stops != null && (stops === 0 ? "Nonstop" : `${stops} ${stops === 1 ? "stop" : "stops"}`),
      formatLeg(leg),
    ].filter(Boolean).join(", "),
    price: flightPriceLabel(flight),
    priceNote: flight.conversion_unavailable ? "Exchange rate unavailable. Showing the quoted currency." : undefined,
    test: isTestData(flight),
  };
}

const hotelOption = (hotel) => ({
  href: hotel.redirect_url || hotel.source_url,
  title: hotel.name,
  meta: hotel.rating != null ? `Rated ${hotel.rating}` : (hotel.summary?.slice(0, 70) ?? hotel.address),
  price: formatMoney(hotel.price, hotel.currency),
  test: isTestData(hotel),
});

function Group({ title, options }) {
  if (!options?.length) return null;
  return (
    <section className="card">
      <h2>{title}</h2>
      <ul className="options">
        {options.map((option, i) => <Option key={i} {...option} />)}
      </ul>
    </section>
  );
}

export default function RecommendedOptions({ flights, hotels }) {
  // ZZ is Duffel's invented test airline. New searches leave it out, but older trips still have it saved.
  const real = flights?.filter((f) => f.itineraries?.[0]?.segments?.[0]?.carrier !== "ZZ");
  return (
    <>
      <Group title="Recommended hotels" options={hotels?.map(hotelOption)} />
      <Group title="Recommended flights" options={real?.map(flightOption)} />
    </>
  );
}
