import React from "react";

interface FormattedMessageProps {
  content: string;
}

function renderInline(text: string): React.ReactNode[] {
  const cleaned = text
    .replace(/`([^`]+)`/g, "$1")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)]+)\)/g, "$1");

  const tokens = cleaned.split(/(\*\*[^*]+\*\*|\*[^*\n]+\*|₹\s?\d[\d,]*)/g);

  return tokens.map((tok, idx) => {
    if (!tok) return null;

    if (tok.startsWith("**") && tok.endsWith("**") && tok.length > 4) {
      return (
        <strong key={idx} className="font-semibold text-slate-950">
          {tok.slice(2, -2)}
        </strong>
      );
    }

    if (tok.startsWith("*") && tok.endsWith("*") && tok.length > 2) {
      return (
        <em key={idx} className="italic text-slate-700">
          {tok.slice(1, -1)}
        </em>
      );
    }

    if (tok.startsWith("₹")) {
      return (
        <span
          key={idx}
          className="inline-flex items-center px-1.5 py-0.5 mx-0.5 rounded-md bg-amber-100/90 border border-amber-200/80 text-amber-950 font-semibold text-[12px]"
        >
          {tok}
        </span>
      );
    }

    return <React.Fragment key={idx}>{tok.replace(/\*/g, "")}</React.Fragment>;
  });
}

export const FormattedMessage: React.FC<FormattedMessageProps> = ({ content }) => {
  const lines = content.split("\n");

  return (
    <div className="space-y-1.5 text-sm leading-relaxed text-slate-800">
      {lines.map((rawLine, idx) => {
        const line = rawLine.trim();
        if (!line || /^[-*_]{3,}$/.test(line)) {
          return <div key={idx} className="h-1" />;
        }

        if (/^#{1,4}\s+/.test(line)) {
          const title = line.replace(/^#{1,4}\s+/, "");
          return (
            <div
              key={idx}
              className="text-[11px] font-extrabold uppercase tracking-wider text-orange-700 pt-2 pb-0.5"
            >
              {renderInline(title)}
            </div>
          );
        }

        if (/^[-*•]\s+/.test(line)) {
          const itemText = line.replace(/^[-*•]\s+/, "");
          return (
            <div
              key={idx}
              className="flex items-start gap-2.5 bg-white/90 hover:bg-orange-50/40 border border-orange-100/90 rounded-xl px-3 py-2 shadow-[0_1px_2px_rgba(0,0,0,0.03)] transition"
            >
              <span className="w-1.5 h-1.5 rounded-full bg-gradient-to-br from-orange-500 to-rose-500 mt-2 shrink-0" />
              <div className="flex-1">{renderInline(itemText)}</div>
            </div>
          );
        }

        const numMatch = line.match(/^(\d+)[.)]\s+(.*)$/);
        if (numMatch) {
          return (
            <div
              key={idx}
              className="flex items-start gap-2.5 bg-white/90 hover:bg-orange-50/40 border border-orange-100/90 rounded-xl px-3 py-2 shadow-[0_1px_2px_rgba(0,0,0,0.03)] transition"
            >
              <span className="w-5 h-5 rounded-full bg-gradient-to-br from-orange-500 to-rose-500 text-white text-[11px] font-bold flex items-center justify-center shrink-0 mt-0.5 shadow-xs">
                {numMatch[1]}
              </span>
              <div className="flex-1">{renderInline(numMatch[2])}</div>
            </div>
          );
        }

        return <p key={idx}>{renderInline(line)}</p>;
      })}
    </div>
  );
};