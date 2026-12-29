import { useState } from "react";
import { createRoot } from "react-dom/client";
import { ForecastCard } from "./ForecastCard";
import { Companion } from "./Companion";
import { readForecast } from "./forecast";
import "../index.css";

const sample = readForecast({
  version: 1, currency: "EUR",
  months: [
    {month: "2030-01", income: "2000", expenses: "1460", fixed: "900", variable: "560", surplus: "540", amount: "120"},
    {month: "2030-02", income: "2000", expenses: "2080", fixed: "900", variable: "1180", surplus: "-80", amount: "900"},
    {month: "2030-03", income: "2000", expenses: null, fixed: "820", variable: null, surplus: null, amount: "820"},
  ],
});

function Preview() {
  const [selected, setSelected] = useState(sample.months[0].month);
  return <main className="mx-auto max-w-md px-4 py-8">
    <p className="eyebrow">Ledgerly · Offline demo</p>
    <h1 className="mb-5 mt-1 text-2xl font-bold">Monthly outlook</h1>
    <div className="rounded-3xl border bg-card p-4 shadow-card">
      <ForecastCard {...sample} selected={selected} onSelect={setSelected} />
    </div>
    <p className="mt-4 text-center text-sm text-muted-foreground">Sample data only · No account connected</p>
  </main>;
}

createRoot(document.getElementById("root")!).render(window.__TAURI__ ? <Companion /> : <Preview />);
