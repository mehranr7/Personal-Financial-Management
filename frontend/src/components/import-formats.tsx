import { ChevronRight } from "lucide-react";
import { useState } from "react";

import paypal from "@/assets/paypal.svg";
import revolut from "@/assets/revolut.svg";
import sparkasse from "@/assets/sparkasse.svg";
import { CommitmentDialog } from "@/components/commitment-dialog";
import { Badge, Card } from "@/components/ui";

const institutions = [
  {
    name: "Sparkasse",
    logo: sparkasse,
    tint: "bg-red-50",
    extensions: "ZIP · CSV",
    formats: [
      {
        extension: ".zip",
        title: "Booked transactions · CAMT.052.001.08",
        description: "Upload the original ZIP archive containing the CAMT XML reports. The XML files can stay inside the archive.",
      },
      {
        extension: ".csv",
        title: "Categorized transactions · Optional",
        description: "Upload a CSV with a Kategorie or Category column alongside the matching CAMT ZIP to add category information.",
      },
    ],
  },
  {
    name: "Revolut",
    logo: revolut,
    tint: "bg-slate-100",
    extensions: "CSV",
    formats: [{
      extension: ".csv",
      title: "Account statement",
      description: "Export the statement as CSV with English column names such as Started Date, Completed Date, Amount and State.",
    }],
  },
  {
    name: "PayPal",
    logo: paypal,
    tint: "bg-blue-50",
    extensions: "CSV",
    formats: [{
      extension: ".csv",
      title: "Activity report",
      description: "Export your activity as CSV with English column names. Include all report fields, such as Transaction ID, Reference Txn ID, Gross, Fee, Net, Balance and Balance Impact.",
    }],
  },
];

export function ImportFormats() {
  const [selected, setSelected] = useState<(typeof institutions)[number] | null>(null);

  return <Card className="p-5">
    <h2 className="text-sm font-bold text-slate-900">Supported banks and services</h2>
    <ul className="mt-3 space-y-2">
      {institutions.map((institution) => <li key={institution.name}>
        <button type="button" aria-haspopup="dialog"
          className="flex w-full items-center gap-3 rounded-xl border bg-white p-2.5 text-left hover:border-primary hover:bg-secondary/30 focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary"
          onClick={() => setSelected(institution)}>
          <span className={`grid size-9 shrink-0 place-items-center rounded-lg ${institution.tint}`}>
            <img src={institution.logo} alt="" className="size-5" />
          </span>
          <span className="min-w-0 flex-1">
            <span className="block text-sm font-semibold text-slate-900">{institution.name}</span>
            <span className="block text-xs text-muted-foreground">{institution.extensions}</span>
          </span>
          <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        </button>
      </li>)}
    </ul>
    {selected && <CommitmentDialog title={`${selected.name} import formats`} onClose={() => setSelected(null)}>
      <ul className="space-y-3">
        {selected.formats.map((format) => <li key={format.extension} className="rounded-lg border p-3">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="info">{format.extension}</Badge>
            <h3 className="text-sm font-semibold">{format.title}</h3>
          </div>
          <p className="mt-1.5 text-sm leading-5 text-muted-foreground">{format.description}</p>
        </li>)}
      </ul>
    </CommitmentDialog>}
  </Card>;
}
