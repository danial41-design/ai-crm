/* ==========================================================================
   Phone numbers, in one place.

   Two sections write phone numbers — clients and teachers — and both need the
   same two operations: one shape to store, another to read. Keeping them here
   means a number typed in either section is stored identically, which is what
   lets a search by digits find it from the other.
   ========================================================================== */

/**
 * Kazakh and Russian numbers to one stored shape, `+7XXXXXXXXXX`.
 *
 * `8 701…`, `7 701…`, `+7 (701) …` and `701…` are the same number written four
 * ways. Storing them verbatim means the same person can be entered four times
 * and found by none of the other three spellings. Anything that is not
 * recognisably an 11-digit +7 number is returned trimmed but untouched —
 * guessing at a foreign number would corrupt it.
 */
export function normalizePhone(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) return "";
  const digits = trimmed.replace(/\D/g, "");
  if (digits.length === 11 && (digits.startsWith("7") || digits.startsWith("8"))) {
    return `+7${digits.slice(1)}`;
  }
  if (digits.length === 10 && digits.startsWith("7")) return `+7${digits}`;
  return trimmed;
}

/** `+7 701 000 00 00` — display only; what is stored stays normalized. */
export function formatPhone(value: string): string {
  const digits = value.replace(/\D/g, "");
  if (!value.startsWith("+7") || digits.length !== 11) return value;
  const [, a, b, c, d] = digits.match(/^7(\d{3})(\d{3})(\d{2})(\d{2})$/) ?? [];
  return a ? `+7 ${a} ${b} ${c} ${d}` : value;
}
