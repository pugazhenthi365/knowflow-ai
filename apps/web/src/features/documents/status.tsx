import type { DocumentStatus } from "@knowflow/shared";
import { CircleCheck, CircleX, Clock, LoaderCircle } from "lucide-react";

import { Badge } from "@/components/ui/badge";

const VIEW = {
  uploaded: { label: "Uploaded", variant: "outline", icon: Clock },
  queued: { label: "Queued", variant: "outline", icon: Clock },
  processing: { label: "Processing", variant: "outline", icon: LoaderCircle },
  indexed: { label: "Ready", variant: "success", icon: CircleCheck },
  failed: { label: "Failed", variant: "destructive", icon: CircleX },
} as const;

export const statusLabel = (status: DocumentStatus) => VIEW[status].label;

export function DocumentStatusBadge({ status }: { status: DocumentStatus }) {
  const { label, variant, icon: Icon } = VIEW[status];
  return (
    <Badge variant={variant}>
      <Icon className={status === "processing" ? "size-3 animate-spin motion-reduce:animate-none" : "size-3"} aria-hidden="true" />
      {label}
    </Badge>
  );
}
