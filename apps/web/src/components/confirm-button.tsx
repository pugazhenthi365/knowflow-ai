import { type ReactNode, useState } from "react";

import { Button, type ButtonProps } from "@/components/ui/button";

interface ConfirmButtonProps extends Omit<ButtonProps, "onClick" | "asChild"> {
  children: ReactNode;
  /** What will happen, shown before the second click. */
  question: string;
  confirmLabel: string;
  onConfirm: () => void;
}

/** A button for actions that cannot be undone: the first click only asks. */
export function ConfirmButton({ children, question, confirmLabel, onConfirm, ...props }: ConfirmButtonProps) {
  const [asking, setAsking] = useState(false);
  if (!asking) {
    return (
      <Button variant="outline" {...props} onClick={() => setAsking(true)}>
        {children}
      </Button>
    );
  }
  return (
    <span role="group" aria-label={question} className="flex flex-wrap items-center gap-2 rounded-lg bg-destructive-soft px-3 py-2">
      <span className="text-sm font-medium">{question}</span>
      <Button
        size="sm"
        autoFocus
        variant="destructive"
        onClick={() => {
          setAsking(false);
          onConfirm();
        }}
      >
        {confirmLabel}
      </Button>
      <Button size="sm" variant="ghost" onClick={() => setAsking(false)}>
        Cancel
      </Button>
    </span>
  );
}
