export function num(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return v.toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: digits });
}

export function metres(v: number | null | undefined): string {
  return v === null || v === undefined ? "—" : `${num(v, 2)} m`;
}

export function gpt(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  return num(v, v < 1 ? 3 : 2);
}

export function pct(v: number | null | undefined): string {
  return v === null || v === undefined ? "—" : `${num(v, 2)} %`;
}

export function deg(v: number | null | undefined): string {
  return v === null || v === undefined ? "—" : `${num(v, 1)}°`;
}

export function compactDoc(doc: string): string {
  return doc.replace(/\s/g, " ");
}

export function examineUrl(docId: string): string {
  const folder = docId.replace(/\s|-/g, "");
  return `https://gq.mines.gouv.qc.ca/documents/EXAMINE/${folder}/`;
}

export function int(v: number | null | undefined): string {
  return v === null || v === undefined ? "—" : v.toLocaleString("en-US");
}
