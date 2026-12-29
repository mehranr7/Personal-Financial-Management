import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, Goal, Pencil, Plus } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { CommitmentDialog } from "@/components/commitment-dialog";
import { Badge, Button, Card, EmptyState, ErrorNotice, Input, LoadingBlock, Money, PageHeader, Progress } from "@/components/ui";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/utils";
import type { SavingsGoal } from "@/types/finance";

type Editor = { goal?: SavingsGoal; mode: "edit" | "contribute" };

export function GoalsPage() {
  const client = useQueryClient();
  const goals = useQuery({ queryKey: ["savings-goals"], queryFn: api.savingsGoals });
  const [editor, setEditor] = useState<Editor | null>(null);
  function saved() {
    setEditor(null);
    void client.invalidateQueries({ queryKey: ["savings-goals"] });
  }
  return <div className="page-grid">
    <PageHeader title="Savings goals" description="Set a target and track how much you have set aside. Update the saved amount as you contribute."
      actions={<Button type="button" onClick={() => setEditor({ mode: "edit" })}><Plus className="size-4" />New goal</Button>} />
    {goals.isError && <ErrorNotice error={goals.error} />}
    {goals.isPending && <LoadingBlock label="Loading savings goals" />}
    {goals.isSuccess && !goals.data.length && <EmptyState title="No savings goals yet" description="Choose a name, target amount and optional date."
      icon={<Goal className="size-5" />} />}
    {!!goals.data?.length && <section className="grid items-start gap-4 lg:grid-cols-2">
      {goals.data.map((goal) => {
        const remaining = Math.max(0, Number(goal.target_amount) - Number(goal.current_amount));
        const progress = Math.min(100, Number(goal.current_amount) / Number(goal.target_amount) * 100);
        const onTrack = goal.target_date && goal.projected_completion_date && goal.projected_completion_date <= goal.target_date;
        return <Card key={goal.id} className="p-5">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <h2 className="section-title break-words">{goal.name}</h2>
              <p className="mt-1 text-xs text-muted-foreground">{goal.target_date ? "Target date · " + formatDate(goal.target_date) : "No target date"}</p>
            </div>
            <Button type="button" variant="ghost" size="icon" aria-label={"Edit " + goal.name}
              onClick={() => setEditor({ goal, mode: "edit" })}><Pencil className="size-4" /></Button>
          </div>
          <div className="mt-4 flex flex-wrap items-baseline justify-between gap-2">
            <p className="text-sm"><Money value={goal.current_amount} currency={goal.currency} className="text-lg font-bold" /> saved of <Money value={goal.target_amount} currency={goal.currency} /></p>
            <Badge tone={remaining ? "neutral" : "positive"}>{remaining ? progress.toFixed(0) + "% funded" : "Funded"}</Badge>
          </div>
          <Progress value={progress} className="mt-3" />
          <dl className="mt-4 grid grid-cols-2 gap-3 text-sm">
            <div><dt className="text-xs text-muted-foreground">Still needed</dt><dd className="font-semibold"><Money value={remaining} currency={goal.currency} /></dd></div>
            <div><dt className="text-xs text-muted-foreground">Planned per month</dt><dd className="font-semibold">{goal.monthly_contribution == null
              ? "Unset" : <Money value={goal.monthly_contribution} currency={goal.currency} />}</dd></div>
            {!!remaining && goal.required_monthly != null && <div><dt className="text-xs text-muted-foreground">Needed per month by target date</dt>
              <dd className="font-semibold"><Money value={goal.required_monthly} currency={goal.currency} /></dd></div>}
            {goal.projected_completion_date && <div><dt className="text-xs text-muted-foreground">Projected finish</dt>
              <dd className={onTrack === false ? "font-semibold text-amber-800" : "font-semibold"}>{formatDate(goal.projected_completion_date)}</dd></div>}
          </dl>
          {!!remaining && goal.target_date && goal.required_monthly == null && <p className="mt-3 text-xs text-muted-foreground">Target date is before the next monthly contribution.</p>}
          <div className="mt-4 flex flex-wrap items-center gap-3 border-t pt-3">
            <Button type="button" size="sm" onClick={() => setEditor({ goal, mode: "contribute" })}><Plus className="size-4" />Add saved amount</Button>
            {!goal.monthly_contribution && !!remaining && <Button type="button" size="sm" variant="ghost" onClick={() => setEditor({ goal, mode: "edit" })}>Set monthly contribution</Button>}
          </div>
        </Card>;
      })}
    </section>}
    <Link to="/planner" className="inline-flex w-fit items-center gap-1 text-sm font-semibold text-primary hover:underline">Explore ways to fund a goal <ArrowUpRight className="size-4" /></Link>
    {editor && <GoalEditor editor={editor} onClose={() => setEditor(null)} onSaved={saved} />}
  </div>;
}

function GoalEditor({ editor, onClose, onSaved }: { editor: Editor; onClose: () => void; onSaved: () => void }) {
  const goal = editor.goal;
  const [name, setName] = useState(goal?.name ?? "");
  const [target, setTarget] = useState(String(goal?.target_amount ?? ""));
  const [saved, setSaved] = useState(String(goal?.current_amount ?? "0"));
  const [date, setDate] = useState(goal?.target_date ?? "");
  const [monthly, setMonthly] = useState(String(goal?.monthly_contribution ?? ""));
  const [addition, setAddition] = useState("");
  const [deleteConfirm, setDeleteConfirm] = useState(false);
  const currency = goal?.currency ?? "EUR";
  const contribution = editor.mode === "contribute";
  const save = useMutation({ mutationFn: () => contribution && goal
    ? api.saveSavingsGoal({ id: goal.id, sync_version: goal.sync_version, current_amount: (Number(goal.current_amount) + Number(addition)).toFixed(4) })
    : api.saveSavingsGoal({ id: goal?.id, name: name.trim(), target_amount: target, current_amount: saved,
      sync_version: goal?.sync_version, target_date: date || null, monthly_contribution: monthly || null, currency }),
    onSuccess: onSaved,
  });
  const remove = useMutation({ mutationFn: () => api.deleteSavingsGoal(goal!.id), onSuccess: onSaved });
  const busy = save.isPending || remove.isPending;
  return <CommitmentDialog title={contribution ? "Add saved amount" : goal ? "Edit savings goal" : "New savings goal"}
    description={contribution ? goal?.name : "Projected dates use your planned contribution starting next month."}
    onClose={() => { if (!busy) onClose(); }}>
    <form className="grid gap-3" onSubmit={(event) => { event.preventDefault(); save.mutate(); }}>
      {contribution ? <>
        <label className="text-sm">Amount added ({currency})<Input className="mt-1" type="number" min="0.01" step="0.01" value={addition}
          onChange={(event) => setAddition(event.target.value)} required /></label>
        <p className="text-xs text-muted-foreground">This records progress in Ledgerly.</p>
      </> : <>
        <label className="text-sm">Goal name<Input className="mt-1" required maxLength={160} value={name} onChange={(event) => setName(event.target.value)} /></label>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="text-sm">Target amount ({currency})<Input className="mt-1" required type="number" min="0.01" step="0.01"
            value={target} onChange={(event) => setTarget(event.target.value)} /></label>
          <label className="text-sm">Already saved ({currency})<Input className="mt-1" required type="number" min="0" step="0.01"
            value={saved} onChange={(event) => setSaved(event.target.value)} /></label>
          <label className="text-sm">Target date<Input className="mt-1" type="date" value={date} onChange={(event) => setDate(event.target.value)} /></label>
          <label className="text-sm">Planned per month ({currency})<Input className="mt-1" type="number" min="0.01" step="0.01"
            value={monthly} onChange={(event) => setMonthly(event.target.value)} placeholder="Optional" /></label>
        </div>
      </>}
      {(save.isError || remove.isError) && <ErrorNotice error={save.error ?? remove.error} />}
      {deleteConfirm && <p className="rounded-lg bg-red-50 p-3 text-sm text-red-800">Remove this goal and its saved progress?</p>}
      <div className="flex justify-between gap-2">
        {goal && !contribution && <Button type="button" disabled={busy} variant={deleteConfirm ? "danger" : "ghost"}
          onClick={() => deleteConfirm ? remove.mutate() : setDeleteConfirm(true)}>{deleteConfirm ? "Confirm deletion" : "Delete goal"}</Button>}
        <Button type="submit" className="ml-auto" disabled={busy || (!contribution && !name.trim())}>{contribution ? "Add amount" : "Save goal"}</Button>
      </div>
    </form>
  </CommitmentDialog>;
}
