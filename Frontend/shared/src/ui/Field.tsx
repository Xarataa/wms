"use client";

/**
 * A labelled form field with its own error slot. Doc 02 §5.4, doc 05 §6.
 *
 * The error belongs to the field, not to the form. When Django refuses with
 * `VALIDATION_ERROR` it names each bad field in `details.fields`, and doc 02
 * §5.4 asks for that to reach the person beside the input that caused it —
 * a list of problems at the top of a form makes somebody hunt for which box is
 * wrong.
 *
 * `aria-describedby` and `aria-invalid` are wired here rather than left to
 * callers, because a form with three fields and one mistake is exactly where
 * they get forgotten.
 */

import type { InputHTMLAttributes, ReactNode } from "react";
import { useId } from "react";

import { inputSurface } from "./surfaces";

export interface FieldProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "className" | "id"> {
  readonly label: string;
  /** The server's message for this field, already in the right language. */
  readonly error?: string | null;
  /** Shown under the field when there is no error. */
  readonly hint?: ReactNode;
}

export function Field({ label, error, hint, required, ...rest }: FieldProps) {
  const id = useId();
  const errorId = `${id}-error`;
  const hintId = `${id}-hint`;

  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-label font-medium text-neutral-800">
        {label}
        {required ? (
          <span aria-hidden className="ml-0.5 text-red-700">
            *
          </span>
        ) : null}
      </label>

      <input
        {...rest}
        id={id}
        required={required}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? errorId : hint ? hintId : undefined}
        className={[
          inputSurface,
          "min-h-[var(--field-h)] px-3",
          "text-[length:var(--control-text)] leading-[var(--control-leading)]",
          // Doc 05 §6: never colour alone. The ring turns red, and the message
          // below says what is wrong in words. Overrides the shared shell's
          // neutral ring, which is why it comes after it.
          error ? "ring-red-500" : "",
        ].join(" ")}
      />

      {error ? (
        <p id={errorId} className="text-label text-red-700">
          {error}
        </p>
      ) : hint ? (
        <p id={hintId} className="text-label text-neutral-500">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

/** The same, for a fixed set of choices. Roles and teams (BR-14, BR-67). */
export interface SelectFieldProps {
  readonly label: string;
  readonly value: string;
  readonly onChange: (value: string) => void;
  readonly options: ReadonlyArray<{ readonly value: string; readonly label: string }>;
  readonly error?: string | null;
  readonly hint?: ReactNode;
  readonly disabled?: boolean;
  readonly required?: boolean;
}

export function SelectField({
  label,
  value,
  onChange,
  options,
  error,
  hint,
  disabled,
  required,
}: SelectFieldProps) {
  const id = useId();
  const errorId = `${id}-error`;

  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-label font-medium text-neutral-800">
        {label}
        {required ? (
          <span aria-hidden className="ml-0.5 text-red-700">
            *
          </span>
        ) : null}
      </label>

      <select
        id={id}
        value={value}
        disabled={disabled}
        required={required}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? errorId : undefined}
        onChange={(event) => onChange(event.target.value)}
        className={[
          inputSurface,
          "min-h-[var(--field-h)] px-3",
          "text-[length:var(--control-text)] leading-[var(--control-leading)]",
          error ? "ring-red-500" : "",
        ].join(" ")}
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>

      {error ? (
        <p id={errorId} className="text-label text-red-700">
          {error}
        </p>
      ) : hint ? (
        <p className="text-label text-neutral-500">{hint}</p>
      ) : null}
    </div>
  );
}
