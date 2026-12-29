import { chooseStatements } from "@/companion/files";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, ArrowLeftRight, CheckCircle2, FileArchive, FileSpreadsheet, LockKeyhole, RefreshCw, ShieldCheck, UploadCloud, X } from "lucide-react";
import { type DragEvent, useRef, useState } from "react";
import { api } from "@/lib/api";
import { ImportFormats } from "@/components/import-formats";
import { Badge, Button, Card, EmptyState, Money, PageHeader, Progress } from "@/components/ui";
import type { ImportCommitResult, ImportPreview, ImportPreviewRecord } from "@/types/finance";
import { cn, formatDate, titleCase } from "@/lib/utils";

const accepted = [".csv", ".zip"];
function summaryNumber(preview: ImportPreview, ...keys: string[]) {
  for (const key of keys) {
    if (key in preview.summary) {
      const value = Number(preview.summary[key]);
      if (Number.isFinite(value)) return value;
    }
  }
  return 0;
}

export function ImportsPage() {
  const client = useQueryClient();
  const [fileError, setFileError] = useState("");
  async function pick() {
    if (!window.__TAURI__) return inputRef.current?.click();
    setFileError("");
    try {
      addFiles(await chooseStatements());
    } catch {
      setFileError("Choose accessible CSV or ZIP files totaling at most 8 MiB.");
    }
  }
  const inputRef = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [dragging, setDragging] = useState(false);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [result, setResult] = useState<ImportCommitResult | null>(null);
  const previewMutation = useMutation({ mutationFn: api.previewImport, onSuccess: (value) => { setPreview(value); setResult(null); } });
  const commitMutation = useMutation({ mutationFn: (batchId: string | number) => api.commitImport(batchId), onSuccess: (value) => { setResult(value); void client.invalidateQueries(); } });
  const addFiles = (incoming: File[]) => setFiles((existing) => [...existing, ...incoming.filter((file) => accepted.some((extension) => file.name.toLowerCase().endsWith(extension)) && !existing.some((item) => item.name === file.name && item.size === file.size))]);
  const drop = (event: DragEvent<HTMLDivElement>) => { event.preventDefault(); setDragging(false); addFiles(Array.from(event.dataTransfer.files)); };
  const reset = () => { setFiles([]); setPreview(null); setResult(null); previewMutation.reset(); commitMutation.reset(); };
  const invalid = preview ? summaryNumber(preview, "invalid", "invalid_records", "error_count") : 0;
  const total = preview ? summaryNumber(preview, "record_count", "records", "total", "total_records", "parsed") || preview.items.length : 0;
  const duplicates = preview?.duplicate_count ?? 0;

  return <div className="page-grid animate-fade-up"><PageHeader eyebrow="Data ingestion" title="Import statements" description="Preview and reconcile every record before anything enters your ledger." />
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1.5fr)_minmax(300px,.65fr)]">
      <div className="space-y-4">
        {!preview && !result ? <Card className="p-4 sm:p-6"><div onDragOver={(event) => { event.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={drop} className={cn("soft-grid flex min-h-64 flex-col items-center justify-center rounded-2xl border-2 border-dashed px-6 py-10 text-center transition", dragging ? "border-primary bg-secondary/60" : "border-slate-200 bg-slate-50/40")}><div className="flex size-14 items-center justify-center rounded-2xl bg-secondary text-primary"><UploadCloud className="size-7" /></div><h2 className="mt-4 font-display text-lg font-bold text-slate-900">Drop weekly exports here</h2><p className="mt-1 max-w-md text-sm leading-6 text-muted-foreground">Choose a bank or service to see which export to upload.</p><Button variant="outline" className="mt-4" onClick={pick}>Choose files</Button>{fileError && <p role="alert">{fileError}</p>}<input ref={inputRef} type="file" multiple accept={accepted.join(",")} className="sr-only" onChange={(event) => addFiles(Array.from(event.target.files ?? []))} /></div>{files.length ? <div className="mt-5"><div className="mb-3 flex items-center justify-between"><p className="text-xs font-bold text-slate-700">{files.length} file{files.length === 1 ? "" : "s"} ready</p><button type="button" className="text-xs font-semibold text-primary" onClick={() => setFiles([])}>Clear</button></div><div className="space-y-2">{files.map((file, index) => <div key={`${file.name}-${file.size}`} className="flex items-center gap-3 rounded-xl border bg-white p-3"><div className="flex size-9 items-center justify-center rounded-xl bg-slate-100 text-slate-600">{file.name.toLowerCase().endsWith(".zip") ? <FileArchive className="size-4" /> : <FileSpreadsheet className="size-4" />}</div><div className="min-w-0 flex-1"><p className="truncate text-xs font-semibold text-slate-800">{file.name}</p><p className="text-[10px] text-muted-foreground">{(file.size / 1024).toFixed(1)} KB</p></div><button type="button" className="text-slate-400 hover:text-red-600" onClick={() => setFiles((items) => items.filter((_, itemIndex) => itemIndex !== index))} aria-label={`Remove ${file.name}`}><X className="size-4" /></button></div>)}</div><Button className="mt-4 w-full" size="lg" disabled={previewMutation.isPending} onClick={() => previewMutation.mutate(files)}>{previewMutation.isPending ? <><RefreshCw className="size-4 animate-spin" />Validating and reconciling…</> : <><ShieldCheck className="size-4" />Build import preview</>}</Button>{previewMutation.isError ? <p className="mt-3 rounded-xl bg-red-50 p-3 text-xs text-red-700">{previewMutation.error.message}</p> : null}</div> : null}</Card> : null}

        {preview && !result ? <PreviewPanel preview={preview} total={total} duplicates={duplicates} invalid={invalid} committing={commitMutation.isPending} error={commitMutation.error} onConfirm={() => commitMutation.mutate(preview.batch_id)} onReset={reset} /> : null}
        {result ? <Card className="p-6 text-center sm:p-10"><div className="mx-auto flex size-14 items-center justify-center rounded-2xl bg-emerald-50 text-emerald-700"><CheckCircle2 className="size-7" /></div><h2 className="mt-4 font-display text-xl font-extrabold text-slate-950">Import complete</h2><p className="mt-1 text-sm text-muted-foreground">The batch committed atomically. Original source identities remain available for future duplicate checks.</p><div className="mx-auto mt-6 grid max-w-xl gap-3 sm:grid-cols-3"><ResultStat label="Imported" value={result.imported} /><ResultStat label="Duplicates skipped" value={result.skipped_duplicates} /><ResultStat label="Review items" value={result.reviews_created} /></div><Button className="mt-7" onClick={reset}>Import another export</Button></Card> : null}
      </div>
      <aside className="space-y-4"><ImportFormats /><Card className="p-5"><div className="flex items-center gap-2"><LockKeyhole className="size-4 text-primary" /><h2 className="text-sm font-bold text-slate-900">Local and private</h2></div><p className="mt-2 text-xs leading-5 text-muted-foreground">Files are parsed by the local FastAPI service. Nothing is uploaded to a bank, cloud account, or third-party analytics service.</p></Card><Card className="p-5"><p className="eyebrow">Import guarantees</p><ul className="mt-3 space-y-3 text-xs leading-5 text-slate-600">{["Overlapping exports are deduplicated with stable source identities.", "Pending and reverted activity stays out of finalized totals.", "Potential transfers and refunds are surfaced for review.", "The entire confirmed batch commits or rolls back together."].map((item) => <li key={item} className="flex gap-2"><CheckCircle2 className="mt-0.5 size-3.5 shrink-0 text-emerald-600" />{item}</li>)}</ul></Card></aside>
    </div>
  </div>;
}

function PreviewPanel({ preview, total, duplicates, invalid, committing, error, onConfirm, onReset }: { preview: ImportPreview; total: number; duplicates: number; invalid: number; committing: boolean; error: Error | null; onConfirm: () => void; onReset: () => void }) {
  const ready = summaryNumber(preview, "ready", "valid", "ready_to_import", "importable") || Math.max(0, total - duplicates - invalid);
  const pending = summaryNumber(preview, "non_finalized_count", "pending", "pending_records");
  return <div className="space-y-4"><Card className="p-5"><div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between"><div><p className="eyebrow">Preview ready</p><h2 className="section-title mt-1">Review before committing</h2><p className="mt-1 text-xs text-muted-foreground">Batch {preview.batch_id} · {titleCase(preview.status)}</p></div><Button variant="ghost" size="sm" onClick={onReset}><X className="size-3.5" />Discard preview</Button></div><div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4"><ResultStat label="Parsed" value={total} /><ResultStat label="Ready" value={ready} tone="positive" /><ResultStat label="Duplicates" value={duplicates} /><ResultStat label="Needs attention" value={invalid + pending} tone={invalid ? "negative" : "warning"} /></div>{total ? <Progress value={ready / total * 100} className="mt-5 h-2.5" /> : null}</Card>
    {preview.warnings?.length ? <Card className="overflow-hidden"><div className="border-b bg-amber-50 px-5 py-3"><h3 className="flex items-center gap-2 text-sm font-bold text-amber-900"><AlertCircle className="size-4" />Warnings</h3></div><div className="divide-y">{preview.warnings.slice(0, 12).map((warning, index) => <div key={`${warning.code}-${index}`} className="flex items-start gap-3 px-5 py-3 text-xs"><Badge tone={warning.severity === "error" ? "negative" : warning.severity === "info" ? "info" : "warning"}>{warning.code || warning.severity || "Review"}</Badge><p className="leading-5 text-slate-600">{warning.message || titleCase((warning.code || "Import warning").replaceAll("_", " "))}{warning.row ? ` (row ${warning.row})` : ""}</p></div>)}</div></Card> : null}
    {preview.transfer_candidates?.length ? <Card className="overflow-hidden"><div className="border-b px-5 py-4"><p className="eyebrow">Matching</p><h3 className="section-title mt-1">Potential internal transfers</h3></div><div className="divide-y">{preview.transfer_candidates.slice(0, 8).map((candidate, index) => <div key={candidate.id || `${candidate.outgoing_source_uid}-${index}`} className="grid grid-cols-[auto_1fr_auto] items-center gap-3 px-5 py-3"><div className="flex size-8 items-center justify-center rounded-xl bg-sky-50 text-sky-700"><ArrowLeftRight className="size-4" /></div><div className="min-w-0 text-xs"><p className="truncate font-semibold text-slate-800">{candidate.left_description || "Outgoing transaction"}</p><p className="truncate text-muted-foreground">↔ {candidate.right_description || "Incoming transaction"}{candidate.confidence != null ? ` · ${Math.round(Number(candidate.confidence) * 100)}% match` : ""}</p></div><Money value={Math.abs(Number(candidate.amount))} currency={candidate.currency} className="text-xs font-bold" /></div>)}</div></Card> : null}
    <Card className="overflow-hidden"><div className="border-b px-5 py-4"><p className="eyebrow">Normalized records</p><h3 className="section-title mt-1">Transaction sample</h3></div>{preview.items?.length ? <div className="divide-y">{preview.items.slice(0, 12).map((item, index) => <PreviewRow key={item.source_uid || `${item.posting_date}-${index}`} item={item} />)}</div> : <EmptyState title="No valid records" description="Resolve the reported file errors and create a new preview." />}</Card>
    {error ? <p className="rounded-xl border border-red-200 bg-red-50 p-3 text-xs text-red-700">{error.message}</p> : null}<div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end"><Button variant="outline" onClick={onReset}>Cancel</Button><Button size="lg" onClick={onConfirm} disabled={committing || invalid > 0 || ready <= 0}>{committing ? <><RefreshCw className="size-4 animate-spin" />Committing atomically…</> : <><CheckCircle2 className="size-4" />Confirm {ready} transactions</>}</Button></div>
  </div>;
}

function PreviewRow({ item }: { item: ImportPreviewRecord }) { return <div className="grid grid-cols-[1fr_auto] gap-3 px-5 py-3 text-xs"><div className="min-w-0"><div className="flex items-center gap-2"><p className="truncate font-semibold text-slate-800">{item.description}</p>{item.potential_duplicate ? <Badge>Duplicate</Badge> : item.needs_review ? <Badge tone="warning">Review</Badge> : null}</div><p className="mt-0.5 text-[10px] text-muted-foreground">{formatDate(item.posting_date)} · {titleCase(item.institution)} · {titleCase(item.transaction_type)} · {titleCase(item.status)}</p></div><Money value={item.amount} currency={item.currency} className="font-bold text-slate-800" /></div>; }
function ResultStat({ label, value, tone = "default" }: { label: string; value: number; tone?: "default" | "positive" | "negative" | "warning" }) { return <div className={cn("rounded-xl border bg-slate-50 p-3", tone === "positive" && "border-emerald-200 bg-emerald-50", tone === "negative" && "border-red-200 bg-red-50", tone === "warning" && "border-amber-200 bg-amber-50")}><p className="text-[10px] font-semibold text-muted-foreground">{label}</p><p className="mt-1 font-display text-xl font-extrabold text-slate-900">{value}</p></div>; }
