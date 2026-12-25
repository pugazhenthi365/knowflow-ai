import type { DocumentOut } from "@knowflow/shared";

import { formatBytes, formatDate, plural } from "@/lib/format";
import { Link } from "@/lib/router";

import { DocumentStatusBadge } from "./status";

/** The file's type as a small page, e.g. PDF or MD. */
function FileType({ name }: { name: string }) {
  const extension = name.includes(".") ? (name.split(".").pop() ?? "") : "";
  return (
    <span
      aria-hidden="true"
      className="flex h-11 w-9 shrink-0 items-end justify-center rounded-sm rounded-tr-[10px] bg-accent pb-1 text-[10px] font-bold uppercase text-accent-foreground"
    >
      {extension.slice(0, 4)}
    </span>
  );
}

export function DocumentRows({ base, documents, label }: { base: string; documents: DocumentOut[]; label: string }) {
  return (
    <ul className="divide-y border-y" aria-label={label}>
      {documents.map((d) => (
        <li key={d.id} className="relative flex items-center gap-4 py-3 hover:bg-muted sm:px-2">
          <FileType name={d.original_filename} />
          <div className="min-w-0 flex-1">
            {/* The link covers the whole row. */}
            <Link
              to={`${base}/documents/${d.id}`}
              className="block truncate text-[15px] font-semibold after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:rounded-md focus-visible:after:ring-2 focus-visible:after:ring-ring"
            >
              {d.title}
            </Link>
            <p className="truncate text-[13px] text-muted-foreground">
              {[d.collection_name, d.page_count ? plural(d.page_count, "page") : null, formatBytes(d.size_bytes), formatDate(d.created_at)]
                .filter(Boolean)
                .join(" · ")}
            </p>
            {d.status === "failed" && <p className="mt-0.5 text-[13px] text-destructive">{d.error_message}</p>}
          </div>
          <DocumentStatusBadge status={d.status} />
        </li>
      ))}
    </ul>
  );
}
