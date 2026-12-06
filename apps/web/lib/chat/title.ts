export function deriveThreadTitle(text: string): string {
  const singleLine = text.replace(/\s+/g, " ").trim();
  if (!singleLine) return "New chat";
  return singleLine.length > 80 ? `${singleLine.slice(0, 79)}…` : singleLine;
}
