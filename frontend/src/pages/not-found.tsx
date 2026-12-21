import { ArrowLeft } from "lucide-react";
import { Link } from "react-router-dom";
import { EmptyState } from "@/components/ui";

export function NotFoundPage() {
  return <EmptyState title="Page not found" description="That page does not exist in this local application." action={<Link to="/" className="inline-flex items-center gap-2 rounded-xl bg-primary px-4 py-2.5 text-sm font-semibold text-white"><ArrowLeft className="size-4" />Back to overview</Link>} />;
}
