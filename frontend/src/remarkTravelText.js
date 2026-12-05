const keycaps = /(?:[0-9]\uFE0F?\u20E3)(?:[ \t]*[0-9]\uFE0F?\u20E3)*/gu;
const decorativeEmoji = /(?:\p{Regional_Indicator}{2}|[#*]\uFE0F?\u20E3|\p{Extended_Pictographic}(?:\uFE0F|\p{Emoji_Modifier})*(?:\u200D\p{Extended_Pictographic}(?:\uFE0F|\p{Emoji_Modifier})*)*)/gu;
const lineBreak = /<br\s*\/?>/gi;
const compactDate = /\b(\d{1,2})\s*(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)(?:\s*(\d{4}))?\b/g;

function spaceDates(value) {
  return value.replace(compactDate, (_, day, month, year) => [day, month, year].filter(Boolean).join(" "));
}

function plainText(node) {
  return node.value ?? node.children?.map(plainText).join("") ?? "";
}

function flightDetails(children) {
  return children.flatMap((child, index) => {
    if (child.type !== "text") {
      const startsField = /^(?:outbound|return|fare|(?:price|cost)(?: shown)?)\s*:/i.test(plainText(child));
      return startsField && index > 0 && children[index - 1].type !== "break" ? [{ type: "break" }, child] : [child];
    }
    const spaced = child.value
      .replace(/\s*→\s*/g, " → ")
      .replace(/(\d{1,2}:\d{2})(?=[a-z])/gi, "$1 ")
      .replace(/\b(departs|arrives|on)(?=\d)/gi, "$1 ")
      .replace(/(?<=\d)\+(\d+)\s*days?\b/gi, (_, days) => ` (+${days} day${days === "1" ? "" : "s"})`);
    const fields = spaceDates(spaced).split(/;\s*(?=(?:outbound|return)\b)|\s+(?=(?:(?:fare|price(?: shown)?)\s*:|\((?:Duffel\s+)?sandbox\b))/i);
    return fields.flatMap((value, fieldIndex) => [
      ...(fieldIndex ? [{ type: "break" }] : []),
      ...(value ? [{ ...child, value }] : []),
    ]);
  });
}

function formatSummaryTable(table) {
  const [header, ...rows] = table.children;
  const columns = header?.children.map((cell) => plainText(cell).trim().toLowerCase());
  if (columns?.length !== 2 || !/^(?:item|section|category)$/.test(columns[0]) || columns[1] !== "details" || !rows.length) {
    return;
  }
  table.data = { hProperties: { className: "trip-summary-table" } };
  for (const row of rows) {
    const [label, details] = row.children;
    if (label && details && /^flights?$/i.test(plainText(label).trim())) {
      details.children = flightDetails(details.children);
      details.data = { hProperties: { className: "flight-details-cell" } };
    }
  }
}

export default function remarkTravelText() {
  return function transform(tree) {
    function visit(node) {
      if (!node.children) return;
      node.children = node.children.flatMap((child) => {
        if (child.type === "html" && /^<br\s*\/?>$/i.test(child.value)) {
          return [{ type: "break" }];
        }
        if (child.type === "text") {
          const cleaned = child.value
            .replace(keycaps, (number) => `${number.replace(/\D/g, "")}.`)
            .replace(/🔟/gu, "10.")
            .replace(decorativeEmoji, "");
          return spaceDates(cleaned).split(lineBreak).flatMap((value, index) => [
            ...(index ? [{ type: "break" }] : []),
            ...(value ? [{ ...child, value }] : []),
          ]);
        }
        visit(child);
        if (child.type === "table") formatSummaryTable(child);
        return [child];
      });
    }
    visit(tree);
  };
}
