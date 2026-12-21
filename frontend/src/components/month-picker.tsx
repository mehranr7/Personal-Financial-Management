import { ChevronLeft, ChevronRight } from "lucide-react";
import { Button, Input } from "@/components/ui";

export function offsetMonth(month: string, offset: number) {
  const date = new Date(Number(month.slice(0, 4)), Number(month.slice(5)) - 1 + offset, 1);
  return String(date.getFullYear()) + "-" + String(date.getMonth() + 1).padStart(2, "0");
}

export function currentMonth() {
  const today = new Date();
  return String(today.getFullYear()) + "-" + String(today.getMonth() + 1).padStart(2, "0");
}

export function monthLabel(month: string) {
  return new Intl.DateTimeFormat("en-GB", { month: "short", year: "numeric", timeZone: "UTC" })
    .format(new Date(month.slice(0, 7) + "-01T00:00:00Z"));
}

export function MonthPicker({ month, onChange, max }: { month: string; onChange: (month: string) => void; max?: string }) {
  return <div className="flex items-center gap-1">
    <Button type="button" size="icon" variant="outline" aria-label="Previous month" onClick={() => onChange(offsetMonth(month, -1))}><ChevronLeft className="size-4" /></Button>
    <Input className="w-auto" type="month" aria-label="Selected month" value={month} max={max} onChange={(event) => {
      if (/^\d{4}-(0[1-9]|1[0-2])$/.test(event.target.value) && (!max || event.target.value <= max)) onChange(event.target.value);
    }} />
    <Button type="button" size="icon" variant="outline" aria-label="Next month" disabled={!!max && month >= max} onClick={() => onChange(offsetMonth(month, 1))}><ChevronRight className="size-4" /></Button>
  </div>;
}
