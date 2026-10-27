import * as React from "react";
import { cn } from "@/lib/utils";

export function Textarea({ className, ...props }: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return (
    <textarea
      className={cn("min-h-64 w-full rounded-md border border-zinc-300 p-3 text-sm leading-6", className)}
      {...props}
    />
  );
}
