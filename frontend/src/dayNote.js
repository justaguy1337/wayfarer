export function dayNote(day) {
  if (day.rest_day) return "Rest day";
  if (day.travel_day) return "Travel day";
  return "Nothing scheduled yet";
}
