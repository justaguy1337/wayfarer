export function formatMoney(amount, currency) {
  if (amount == null || amount === "") return "";
  const value = Number(amount);
  if (!Number.isFinite(value)) return [currency, amount].filter(Boolean).join(" ");

  const locale = currency === "INR" ? "en-IN" : "en";
  if (/^[A-Z]{3}$/.test(currency ?? "")) {
    return new Intl.NumberFormat(locale, {
      style: "currency", currency, currencyDisplay: "code", minimumFractionDigits: 0,
    }).format(value);
  }
  return new Intl.NumberFormat(locale, { maximumFractionDigits: 2 }).format(value);
}

export function flightPriceLabel(flight) {
  const price = formatMoney(flight.price ?? flight.total_amount, flight.currency);
  if (price && flight.original_currency && flight.original_currency !== flight.currency) {
    return `≈ ${price}`;
  }
  return price;
}
