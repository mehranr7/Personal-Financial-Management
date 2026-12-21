import PlotImport from "react-plotly.js";
import type { Config, Data, Layout } from "plotly.js";
import { cn } from "@/lib/utils";

const transparent = "rgba(0,0,0,0)";

// react-plotly.js is published as CommonJS with an `__esModule` marker. Vite's
// development interop can therefore expose the component one level deeper
// than its TypeScript declaration suggests.
const Plot = (
  (PlotImport as unknown as { default?: typeof PlotImport }).default ?? PlotImport
) as typeof PlotImport;

export function FinancialChart({ data, layout, className }: { data: Data[]; layout?: Partial<Layout>; className?: string }) {
  const config: Partial<Config> = {
    responsive: true,
    displaylogo: false,
    modeBarButtonsToRemove: ["lasso2d", "select2d", "autoScale2d"],
    scrollZoom: false,
  };
  return (
    <div className={cn("h-72 w-full", className)}>
      <Plot
        data={data}
        layout={{
          autosize: true,
          height: 288,
          margin: { l: 42, r: 16, t: 12, b: 42 },
          paper_bgcolor: transparent,
          plot_bgcolor: transparent,
          font: { family: "Inter, sans-serif", color: "#64748b", size: 11 },
          hoverlabel: { bgcolor: "#173c3f", bordercolor: "#173c3f", font: { color: "#fff" } },
          xaxis: { gridcolor: transparent, zerolinecolor: transparent, tickfont: { size: 10 } },
          yaxis: { gridcolor: "#e6eeeb", zerolinecolor: "#d4e0dc", tickfont: { size: 10 } },
          showlegend: true,
          legend: { orientation: "h", x: 0, y: 1.15, font: { size: 11 } },
          hovermode: "x unified",
          ...layout,
        }}
        config={config}
        useResizeHandler
        className="h-full w-full"
        style={{ width: "100%", height: "100%" }}
      />
    </div>
  );
}
