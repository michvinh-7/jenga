"use client";

import * as Dialog from "@radix-ui/react-dialog";
import { useState, type ComponentProps, type ReactNode } from "react";
import { cn } from "../../lib/utils";

/**
 * A sheet on Radix Dialog (Escape closes it, focus moves in and returns to what opened it).
 * A bottom sheet on phones, a side sheet from `md` up.
 */
export function Sheet({
  open,
  onClose,
  label,
  children,
}: {
  open: boolean;
  onClose(): void;
  /** Accessible name of the dialog. */
  label: string;
  children: ReactNode;
}) {
  // Radix returns focus only to a Trigger. The sheet is opened from a tower block, not a trigger, so remember
  // what had focus when the sheet mounted and hand focus back to it on close.
  const [opener] = useState<Element | null>(() => (typeof document === "undefined" ? null : document.activeElement));
  return (
    <Dialog.Root open={open} onOpenChange={(o) => !o && onClose()} modal={false}>
      <Dialog.Portal>
        <Dialog.Content
          aria-label={label}
          aria-labelledby={undefined}
          aria-describedby={undefined}
          // Not modal on purpose: the tower stays usable beside the sheet (pull, hover, the override log), and the
          // sheet closes only on Escape or its Close button, as the old card did.
          onInteractOutside={(e) => e.preventDefault()}
          onCloseAutoFocus={(e) => {
            e.preventDefault();
            if (opener instanceof HTMLElement || opener instanceof SVGElement) opener.focus();
          }}
          className={cn(
            "fixed z-50 flex flex-col overflow-y-auto bg-panel p-5 text-ink shadow-2xl outline-none",
            "inset-x-0 bottom-0 max-h-[88dvh] rounded-t-2xl border-0 border-t border-solid border-line pb-[max(1.25rem,env(safe-area-inset-bottom))]",
            "md:inset-y-0 md:left-auto md:right-0 md:max-h-none md:w-[440px] md:rounded-none md:border-l md:border-t-0 md:pb-5",
          )}
        >
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export function SheetTitle(props: ComponentProps<typeof Dialog.Title>) {
  return <Dialog.Title {...props} className={cn("m-0 text-lg font-bold [overflow-wrap:anywhere]", props.className)} />;
}

export const SheetClose = Dialog.Close;
