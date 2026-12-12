import { useRef, type ClipboardEvent, type KeyboardEvent } from "react";

const LENGTH = 6;

export function OtpInput({
  value,
  onChange,
  disabled,
  label,
}: {
  value: string;
  onChange: (next: string) => void;
  disabled?: boolean;
  label: string;
}) {
  const refs = useRef<Array<HTMLInputElement | null>>([]);
  const digits = Array.from({ length: LENGTH }, (_, index) => value[index] ?? "");
  const focus = (index: number) => refs.current[Math.max(0, Math.min(LENGTH - 1, index))]?.focus();

  const fillCode = (next: string) => {
    onChange(next);
    focus(next.length);
  };

  const typeDigit = (index: number, digit: string) => {
    if (!/^\d$/.test(digit)) return;
    const next = digits.slice();
    next[index] = digit;
    onChange(next.join("").slice(0, LENGTH));
    focus(index + 1);
  };

  const keyDown = (index: number, event: KeyboardEvent<HTMLInputElement>) => {
    if (/^\d$/.test(event.key)) {
      event.preventDefault();
      typeDigit(index, event.key);
    } else if (event.key === "Backspace") {
      event.preventDefault();
      if (digits[index]) onChange(value.slice(0, index));
      else {
        onChange(value.slice(0, Math.max(0, index - 1)));
        focus(index - 1);
      }
    } else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      focus(index + (event.key === "ArrowLeft" ? -1 : 1));
    }
  };

  const paste = (event: ClipboardEvent<HTMLInputElement>) => {
    const next = event.clipboardData.getData("text").replace(/\D/g, "").slice(0, LENGTH);
    if (!next) return;
    event.preventDefault();
    fillCode(next);
  };

  return (
    <fieldset className="min-w-0">
      <legend className="mb-2 text-sm font-medium">{label}</legend>
      <div className="grid grid-cols-6 gap-1 sm:gap-2">
        {digits.map((digit, index) => (
          <input
            key={index}
            ref={(node) => {
              refs.current[index] = node;
            }}
            type="text"
            inputMode="numeric"
            autoComplete={index === 0 ? "one-time-code" : "off"}
            aria-label={`Digit ${index + 1}`}
            value={digit}
            disabled={disabled}
            onChange={(event) => {
              const input = event.target.value;
              // Mobile one-time-code autofill delivers the whole code in one input event.
              if (index === 0 && input.length === LENGTH && /^\d+$/.test(input)) fillCode(input);
              else typeDigit(index, input.slice(-1));
            }}
            onKeyDown={(event) => keyDown(index, event)}
            onPaste={paste}
            className="h-12 w-full min-w-0 rounded-md border border-input text-center tabular-nums shadow-xs outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-50"
          />
        ))}
      </div>
    </fieldset>
  );
}
