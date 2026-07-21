"use client";

interface ToggleSwitchProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
  label: string;
}

export function ToggleSwitch({ checked, onChange, disabled = false, label }: ToggleSwitchProps) {
  return (
    <label className="flex items-center gap-2.5 cursor-pointer group/toggle select-none">
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={label}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={`
          relative inline-flex h-5 w-9 shrink-0 rounded-full
          transition-colors duration-200 ease-in-out
          focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50 focus-visible:ring-offset-2
          disabled:opacity-40 disabled:cursor-not-allowed
          ${checked ? "bg-primary" : "bg-zinc-200"}
        `}
      >
        <span
          className={`
            pointer-events-none inline-block h-4 w-4 rounded-full bg-white shadow-sm
            transform transition-transform duration-200 ease-in-out
            ${checked ? "translate-x-[18px]" : "translate-x-[2px]"}
            mt-[2px]
          `}
        />
      </button>
      <span className="text-zinc-500 text-[12px] group-hover/toggle:text-zinc-700 transition-colors">
        {label}
      </span>
    </label>
  );
}
