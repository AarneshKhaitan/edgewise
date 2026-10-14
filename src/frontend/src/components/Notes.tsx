import type { ReactNode } from "react";

/** A numbered mark beside the figure it qualifies, linking to its note under the release. */
export function NoteMark({ n, scope }: { n: number; scope: string }) {
  return (
    <sup className="note-mark">
      <a href={`#${scope}-note-${n}`} aria-label={`Note ${n}`}>
        {n}
      </a>
    </sup>
  );
}

/** The notes block: each entry is the full text a mark points to, in mark order. */
export function Notes({ scope, notes, label = "Notes" }: { scope: string; notes: ReactNode[]; label?: string }) {
  if (notes.length === 0) return null;
  return (
    <ol className="release-notes" aria-label={label}>
      {notes.map((note, i) => (
        <li key={i} id={`${scope}-note-${i + 1}`}>
          <span className="note-num">{i + 1}</span>
          <span>{note}</span>
        </li>
      ))}
    </ol>
  );
}
