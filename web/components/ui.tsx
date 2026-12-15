/**
 * Building blocks shared by the screens: the page frame, buttons, option buttons and icons.
 * Dark and minimal (PRD 14.1); every control is at least 48 px high (PRD 17.6) and shows a
 * visible focus ring (globals.css).
 */

import type { ButtonHTMLAttributes, ReactNode } from "react";

/**
 * One screen: a short header line, the content centered in the free height, and the actions at
 * the bottom, in reach of the thumb. The header and footer keep their height, so content does not
 * jump when their text changes.
 */
export function Frame({ top, children, bottom }: { top?: ReactNode; children: ReactNode; bottom?: ReactNode }) {
  return (
    <div className="mx-auto flex min-h-dvh w-full max-w-md flex-col px-5 pt-[max(0.75rem,env(safe-area-inset-top))] pb-[max(1.5rem,env(safe-area-inset-bottom))]">
      <div className="flex min-h-12 shrink-0 items-center justify-between gap-4 text-sm text-muted">{top}</div>
      <div className="flex flex-1 flex-col justify-center gap-6 py-6">{children}</div>
      {bottom === undefined ? null : <div className="flex shrink-0 flex-col gap-3">{bottom}</div>}
    </div>
  );
}

type Variant = "primary" | "secondary" | "quiet";

const VARIANTS: Record<Variant, string> = {
  primary: "bg-foreground text-background hover:bg-white active:bg-neutral-300",
  secondary: "border border-border bg-surface text-foreground hover:border-neutral-600 active:bg-neutral-900",
  quiet: "text-muted hover:text-foreground active:text-foreground",
};

export function Button({
  variant = "primary",
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return (
    <button
      type="button"
      className={`inline-flex min-h-14 w-full items-center justify-center gap-2 rounded-xl px-5 text-base font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${VARIANTS[variant]} ${className}`}
      {...props}
    />
  );
}

/** A large answer button for choices and talk options, with the key that picks it (1 to 3). */
export function OptionButton({
  shortcut,
  children,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { shortcut: number }) {
  return (
    <button
      type="button"
      aria-keyshortcuts={String(shortcut)}
      className="flex min-h-16 w-full items-center gap-4 rounded-2xl border border-border bg-surface px-4 py-3 text-left text-lg leading-snug transition-colors hover:border-neutral-600 active:bg-neutral-900 disabled:cursor-not-allowed disabled:opacity-40"
      {...props}
    >
      <span
        aria-hidden="true"
        className="flex size-8 shrink-0 items-center justify-center rounded-lg border border-border font-mono text-sm text-muted"
      >
        {shortcut}
      </span>
      <span>{children}</span>
    </button>
  );
}

/** The main heading of a screen. */
export function Title({ id, children, className = "" }: { id?: string; children: ReactNode; className?: string }) {
  return (
    <h1 id={id} className={`text-balance text-3xl font-semibold tracking-tight ${className}`}>
      {children}
    </h1>
  );
}

export function Text({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <p className={`text-pretty text-base leading-relaxed text-muted ${className}`}>{children}</p>;
}

/** A small label above a heading. */
export function Eyebrow({ children }: { children: ReactNode }) {
  return <p className="text-sm font-medium text-muted">{children}</p>;
}

// ---------------------------------------------------------------------------------------------
// Icons (inline SVG, decorative: the buttons carry the text)
// ---------------------------------------------------------------------------------------------

const iconProps = { "aria-hidden": true, fill: "currentColor", focusable: false } as const;

export function PauseIcon({ className = "size-10" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} {...iconProps}>
      <rect x="6" y="4.5" width="4" height="15" rx="1.2" />
      <rect x="14" y="4.5" width="4" height="15" rx="1.2" />
    </svg>
  );
}

export function PlayIcon({ className = "size-10" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} {...iconProps}>
      <path d="M8 5.2v13.6a1 1 0 0 0 1.5.86l11-6.8a1 1 0 0 0 0-1.72l-11-6.8A1 1 0 0 0 8 5.2Z" />
    </svg>
  );
}

export function HeadphonesIcon({ className = "size-6" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} aria-hidden={true} focusable={false} fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round">
      <path d="M4 15v-3a8 8 0 0 1 16 0v3" />
      <rect x="3" y="14" width="4.5" height="6.5" rx="1.5" />
      <rect x="16.5" y="14" width="4.5" height="6.5" rx="1.5" />
    </svg>
  );
}

/** Three bars that move while a sound plays (still when the listener asks for reduced motion). */
export function SoundBars({ active }: { active: boolean }) {
  return (
    <span aria-hidden="true" className="flex h-5 items-end gap-1">
      {[0, 1, 2].map((bar) => (
        <span
          key={bar}
          className={`w-1 rounded-full bg-foreground ${active ? "sound-bar" : "h-1 opacity-40"}`}
          style={active ? { animationDelay: `${bar * 140}ms` } : undefined}
        />
      ))}
    </span>
  );
}

export function MicIcon({ className = "size-10" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} aria-hidden={true} focusable={false} fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round">
      <rect x="9" y="3" width="6" height="11.5" rx="3" fill="currentColor" stroke="none" />
      <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0" />
      <path d="M12 18v3" />
    </svg>
  );
}

export function StopIcon({ className = "size-10" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} {...iconProps}>
      <rect x="6" y="6" width="12" height="12" rx="2" />
    </svg>
  );
}
