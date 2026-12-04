"use client";

import { useId, useRef, type RefObject } from "react";
import { Button } from "@/components/ui/Button";
import { DialogFrame } from "@/components/ui/DialogFrame";

export type ConfirmDialogProps = {
  open: boolean;
  title: string;
  description: string;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: "default" | "danger";
  busy?: boolean;
  restoreFocusRef?: RefObject<HTMLElement | null>;
  secondaryLabel?: string;
  onSecondary?: () => void;
  onConfirm: () => void;
  onCancel: () => void;
};

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel = "Confirm",
  cancelLabel = "Cancel",
  tone = "default",
  busy = false,
  restoreFocusRef,
  secondaryLabel,
  onSecondary,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  const titleId = useId();
  const descriptionId = useId();
  const cancelRef = useRef<HTMLButtonElement>(null);

  return (
    <DialogFrame
      open={open}
      titleId={titleId}
      descriptionId={descriptionId}
      elevated
      initialFocusRef={cancelRef}
      restoreFocusRef={restoreFocusRef}
      dismissDisabled={busy}
      onDismiss={onCancel}
    >
      <h2 id={titleId} className="kern-dialog-title">
        {title}
      </h2>
      <p id={descriptionId} className="kern-dialog-body">
        {description}
      </p>
      <div className="kern-dialog-actions">
        <Button
          ref={cancelRef}
          variant="secondary"
          disabled={busy}
          onClick={onCancel}
        >
          {cancelLabel}
        </Button>
        {secondaryLabel && onSecondary ? (
          <Button variant="danger" disabled={busy} onClick={onSecondary}>
            {secondaryLabel}
          </Button>
        ) : null}
        <Button
          variant={tone === "danger" ? "danger" : "default"}
          disabled={busy}
          aria-busy={busy || undefined}
          onClick={onConfirm}
        >
          {confirmLabel}
        </Button>
      </div>
    </DialogFrame>
  );
}
