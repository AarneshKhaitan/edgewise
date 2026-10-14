/** The back-link arrow, drawn (lucide's arrow-left path) so it renders the same in every font. */
export function BackArrow() {
  return (
    <svg
      className="back-arrow"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d="m12 19-7-7 7-7" />
      <path d="M19 12H5" />
    </svg>
  );
}

/** What a back link says to a screen reader, so it never shares a name with the rail's own link. */
export function BackLabel() {
  return <span className="sr-only">Back to </span>;
}
