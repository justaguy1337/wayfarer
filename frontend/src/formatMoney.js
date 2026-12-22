export function formatMoney(amount, currency) {
  if (amount == null || amount === "") return "";
  const value = Number(amount);
  if (!Number.isFinite(value)) return [currency, amount].filter(Boolean).join(" ");

  const locale = currency === "INR" ? "en-IN" : "en-GB";
  const digits = { minimumFractionDigits: 0, maximumFractionDigits: Math.abs(value) >= 1000 ? 0 : 2 };
  if (/^[A-Z]{3}$/.test(currency ?? "")) {
    return new Intl.NumberFormat(locale, { style: "currency", currency, ...digits }).format(value);
  }
  return new Intl.NumberFormat(locale, digits).format(value);
}

export function flightPriceLabel(flight) {
  const price = formatMoney(flight.price ?? flight.total_amount, flight.currency);
  if (price && flight.original_currency && flight.original_currency !== flight.currency) {
    return `≈ ${price}`;
  }
  return price;
}

// Older saved flights have no marker, and they all came from a Duffel test key.
export function isTestData(item) {
  return item?.live_mode === false || (item?.live_mode == null && !!item?.id?.startsWith?.("off_"));
}

// True when a budget amount comes from test prices, including a price multiplied by travellers or nights.
export function usesTestPrice(amount, items) {
  const matches = items.filter((item) => {
    const times = amount / Number(item?.price);
    return times > 0.99 && times < 9.5 && Math.abs(times - Math.round(times)) < 0.01;
  });
  return matches.length > 0 && matches.every(isTestData);
}
