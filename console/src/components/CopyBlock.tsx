import React, { useRef, useState } from "react";
import { Check, Copy } from "lucide-react";

const BUTTON_LABEL = {
  idle: "คัดลอก",
  copied: "คัดลอกแล้ว",
  selected: "เลือกข้อความแล้ว กด Ctrl+C",
} as const;

/** A shell/JSON snippet with a one-click copy button (falls back to selecting the text when the clipboard is blocked). */
export const CopyBlock: React.FC<{ label: string; text: string; testId?: string }> = ({ label, text, testId }) => {
  const [state, setState] = useState<"idle" | "copied" | "selected">("idle");
  const preRef = useRef<HTMLPreElement>(null);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setState("copied");
    } catch {
      const pre = preRef.current;
      const selection = window.getSelection();
      if (pre && selection) {
        const range = document.createRange();
        range.selectNodeContents(pre);
        selection.removeAllRanges();
        selection.addRange(range);
      }
      setState("selected");
    }
    window.setTimeout(() => setState("idle"), 2200);
  };

  return (
    <div className="overflow-hidden rounded-lg border border-slate-200 bg-slate-900" data-testid={testId}>
      <div className="flex items-center justify-between gap-2 px-3 py-1.5 text-[11px] text-slate-300">
        <span className="truncate">{label}</span>
        <button
          type="button"
          onClick={() => void copy()}
          className="inline-flex shrink-0 items-center gap-1 rounded-md border border-slate-600 px-2 py-0.5 hover:bg-slate-800"
        >
          {state === "copied" ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
          {BUTTON_LABEL[state]}
        </button>
      </div>
      <pre ref={preRef} className="overflow-x-auto px-3 pb-3 text-[12px] leading-5 text-emerald-200">
        <code>{text}</code>
      </pre>
    </div>
  );
};
