const LOCALE = "en-GB";

function parse(iso) {
  const date = new Date(`${String(iso).slice(0, 10)}T00:00:00`);
  return Number.isNaN(date.getTime()) ? null : date;
}

export function formatDate(iso, options) {
  const date = iso && parse(iso);
  return date ? date.toLocaleDateString(LOCALE, options) : (iso ?? "");
}

export function formatRange(start, end) {
  const [a, b] = [parse(start), parse(end)];
  if (!a || !b) return [start, end].filter(Boolean).join(" – ");
  const full = { day: "numeric", month: "long", year: "numeric" };
  if (start === end) return a.toLocaleDateString(LOCALE, full);
  const sameYear = a.getFullYear() === b.getFullYear();
  const sameMonth = sameYear && a.getMonth() === b.getMonth();
  const first = sameMonth ? { day: "numeric" } : sameYear ? { day: "numeric", month: "long" } : full;
  return `${a.toLocaleDateString(LOCALE, first)} – ${b.toLocaleDateString(LOCALE, full)}`;
}

// "3 Jan, 01:32 – 07:26", with the arrival date added when it differs.
export function formatLeg(leg) {
  const from = leg?.segments?.[0]?.departure_time;
  const to = leg?.segments?.at(-1)?.arrival_time;
  if (!from || !to) return null;
  const day = (value) => formatDate(value, { day: "numeric", month: "short" });
  const time = (value) => value.slice(11, 16);
  return `${day(from)}, ${time(from)} – ${day(from) === day(to) ? "" : `${day(to)}, `}${time(to)}`;
}
