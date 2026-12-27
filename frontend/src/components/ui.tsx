import type {
  ButtonHTMLAttributes,
  InputHTMLAttributes,
  ReactNode,
  SelectHTMLAttributes,
  TextareaHTMLAttributes,
} from "react";
import { forwardRef } from "react";
import { Link, type LinkProps } from "react-router-dom";

/** The starter's few form and layout primitives, styled only with the semantic
 *  tokens in `src/index.css`. Serialbox's visual design is a later milestone;
 *  these are deliberately plain. */

const BUTTON_VARIANTS = {
  primary: "bg-accent text-accent-ink hover:opacity-90 disabled:opacity-50 aria-disabled:opacity-50",
  secondary:
    "border border-border-strong bg-transparent text-text hover:bg-chip disabled:text-faint aria-disabled:text-faint",
  danger:
    "border border-danger bg-transparent text-danger hover:bg-chip disabled:opacity-50 aria-disabled:opacity-50",
} as const;

/** A link drawn as a button, for an action that is a place to go (Add a
 *  person, Edit). It stays a link: it opens in a new tab, and it is announced
 *  as what it is. */
export function ButtonLink({
  variant = "primary",
  className = "",
  ...props
}: LinkProps & { variant?: keyof typeof BUTTON_VARIANTS }) {
  return (
    <Link
      className={`inline-flex max-w-full items-center justify-center gap-1.5 rounded-sm px-3 py-1.5 text-sm font-medium wrap-anywhere transition-colors ${BUTTON_VARIANTS[variant]} ${className}`}
      {...props}
    />
  );
}

export function Button({
  variant = "primary",
  className = "",
  pending = false,
  onClick,
  children,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: keyof typeof BUTTON_VARIANTS;
  /** Waiting on its own request: unavailable, and said so, but it keeps the
   *  keyboard. `disabled` would drop the focused control to `<body>`. A press
   *  is refused here, the form's submission with it, so two presses are still
   *  one request. `disabled` stays for a control that *cannot* act. */
  pending?: boolean;
}) {
  return (
    <button
      className={`inline-flex max-w-full items-center justify-center gap-1.5 rounded-sm px-3 py-1.5 text-sm font-medium wrap-anywhere transition-colors disabled:cursor-not-allowed aria-disabled:cursor-not-allowed ${BUTTON_VARIANTS[variant]} ${className}`}
      aria-disabled={pending || undefined}
      onClick={(event) => {
        if (pending) event.preventDefault();
        else onClick?.(event);
      }}
      {...props}
    >
      {children}
    </button>
  );
}

// 16 px text below 768 px: iOS Safari zooms the page when a control under 16 px
// takes focus, and never zooms back.
const CONTROL_CLASSES =
  "w-full rounded-sm border border-border-strong bg-surface px-2.5 py-1.5 text-sm text-text " +
  "placeholder:text-muted focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent " +
  "disabled:opacity-60 max-md:text-base";

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(
  function Input({ className = "", ...props }, ref) {
    return <input ref={ref} className={`${CONTROL_CLASSES} ${className}`} {...props} />;
  },
);

export const Select = forwardRef<HTMLSelectElement, SelectHTMLAttributes<HTMLSelectElement>>(
  function Select({ className = "", ...props }, ref) {
    return <select ref={ref} className={`${CONTROL_CLASSES} ${className}`} {...props} />;
  },
);

export const Textarea = forwardRef<
  HTMLTextAreaElement,
  TextareaHTMLAttributes<HTMLTextAreaElement>
>(function Textarea({ className = "", rows = 3, ...props }, ref) {
  return <textarea ref={ref} rows={rows} className={`${CONTROL_CLASSES} ${className}`} {...props} />;
});

/** A status, as a labelled chip: the word carries the meaning, never the
 *  colour alone (`docs/design.md` → *Principles*, 4). */
export function Chip({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <span
      className={`inline-flex shrink-0 items-center rounded-sm border border-border-strong px-1.5 py-0.5 text-xs font-medium text-muted ${className}`}
    >
      {children}
    </span>
  );
}

export function Field({
  label,
  required,
  error,
  hint,
  children,
  className = "",
}: {
  label: string;
  required?: boolean;
  error?: string;
  hint?: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <label className={`block ${className}`}>
      <span className="mb-1 block text-xs font-medium text-muted">
        {label}
        {required && <span className="text-danger"> *</span>}
      </span>
      {children}
      {hint && <span className="mt-1 block text-xs text-muted">{hint}</span>}
      {error && <span className="mt-1 block text-xs text-danger">{error}</span>}
    </label>
  );
}

/** A failure, said where the control that failed is. */
export function ErrorBanner({ message, id }: { message: string | null; id?: string }) {
  if (!message) return null;
  return (
    <div
      id={id}
      role="alert"
      className="rounded-sm border border-danger px-3 py-2 text-sm text-danger"
    >
      {message}
    </div>
  );
}

/** A titled panel. The heading is an h3 because every consumer sits under a
 *  page h1 and a section h2 (the Settings sections) or is the only heading on
 *  a screen of its own (the sign-in screens, where `level` says so). */
export function Card({
  title,
  description,
  level = 3,
  children,
}: {
  title: string;
  description?: string;
  level?: 2 | 3;
  children: ReactNode;
}) {
  const Heading = level === 2 ? "h2" : "h3";
  return (
    <section className="rounded-md border border-border bg-surface p-4">
      <Heading className="text-sm font-semibold text-text">{title}</Heading>
      {description && <p className="mt-0.5 text-xs text-muted">{description}</p>}
      <div className="mt-3">{children}</div>
    </section>
  );
}

export function EmptyState({ children }: { children: ReactNode }) {
  return (
    <div className="rounded-md border border-dashed border-border-strong px-6 py-10 text-center text-sm text-muted">
      {children}
    </div>
  );
}

/** A page's h1. */
export function PageTitle({ children }: { children: ReactNode }) {
  return <h1 className="text-xl font-semibold text-text">{children}</h1>;
}
