import type { DomesticParameter } from "@/lib/api/domesticWater";

export const parameterLabels: Record<DomesticParameter, string> = {
  hardness: "Hardness", tds: "Total dissolved solids (TDS)", ph: "pH", chloride: "Chloride",
  iron: "Iron", sulphate: "Sulphate", alkalinity: "Alkalinity", magnesium: "Magnesium",
  arsenic: "Arsenic", uranium_raw_ug_l: "Uranium", nitrate: "Nitrate", fluoride: "Fluoride",
  e_coli: "E. coli", total_coliform: "Total coliform",
};

const readingFormat = new Intl.NumberFormat("en-IN", { maximumSignificantDigits: 8 });
const stationDate = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeZone: "UTC" });

export function readingNumber(value: number) {
  return readingFormat.format(value);
}

export function displayDate(date: string) {
  return stationDate.format(new Date(date));
}

export function showReading(value: number | null | undefined, unit: string) {
  if (value == null) return "Unavailable";
  return unit === "pH" ? readingNumber(value) : `${readingNumber(value)} ${unit}`;
}
