"use client";

/**
 * Language, held in the browser and read through React. Doc 05 §1, §4.
 *
 * Doc 05 §4 puts UI preferences in `localStorage`, and this is one: the
 * person's own choice about their own screen. Nothing here reaches the server.
 *
 * `localStorage` is the store and React subscribes to it, rather than React
 * holding the value and writing through. Two reasons, and the second is the one
 * that decided it:
 *
 * - **Hydration.** A static export renders every page at build time, where
 *   there is no `localStorage`. Reading it during render would make the built
 *   HTML and the browser's first render disagree, and React throws the whole
 *   tree away — a visible flash on a screen somebody is trying to work from.
 *   `getServerSnapshot` gives the build a definite answer: Georgian.
 * - **Two tabs.** A manager with the app open twice should not see two
 *   different languages. The `storage` event carries the change across.
 *
 * The obvious alternative — `useState` plus an effect that reads storage — is
 * what this replaced. It works, but it sets state synchronously inside an
 * effect, which cascades an extra render at every mount and is what React's own
 * lint rule warns about.
 */

import { useCallback, useEffect, useMemo, useSyncExternalStore } from "react";

import {
  DEFAULT_LANGUAGE,
  initialLanguage,
  LANGUAGE_STORAGE_KEY,
  type Language,
  type Translator,
  translatorFor,
} from "./index";

/**
 * Same-tab subscribers.
 *
 * The `storage` event fires in *other* tabs only, by design, so a change made
 * here would not reach the components in this one without an emitter.
 */
const listeners = new Set<() => void>();

function subscribe(onChange: () => void): () => void {
  listeners.add(onChange);
  window.addEventListener("storage", onChange);
  return () => {
    listeners.delete(onChange);
    window.removeEventListener("storage", onChange);
  };
}

function getSnapshot(): Language {
  return initialLanguage(window.localStorage.getItem(LANGUAGE_STORAGE_KEY));
}

/**
 * What the build renders, and what the browser hydrates against.
 *
 * Georgian, always. Doc 05 §2.2 makes it the default rather than a guess, so
 * this is the honest answer at a moment when nobody's preference is knowable.
 */
function getServerSnapshot(): Language {
  return DEFAULT_LANGUAGE;
}

/**
 * Put the chosen language on `<html lang>`.
 *
 * Screen readers pick their pronunciation from this attribute and browsers
 * hyphenate by it, and Georgian and English break words differently. Getting it
 * wrong is silent: the screen reads correctly to anyone looking at it, and
 * wrongly to the one person who is not.
 *
 * Exported so it can be tested without a renderer, and called from two places
 * that both need it — see `LanguageProvider` for the one that was missing.
 */
export function syncDocumentLanguage(language: Language): void {
  if (typeof document === "undefined") return;
  if (document.documentElement.lang !== language) {
    document.documentElement.lang = language;
  }
}

export function useLanguage(): {
  readonly language: Language;
  readonly setLanguage: (language: Language) => void;
} {
  const language = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);

  const setLanguage = useCallback((next: Language) => {
    window.localStorage.setItem(LANGUAGE_STORAGE_KEY, next);
    syncDocumentLanguage(next);
    for (const notify of listeners) notify();
  }, []);

  return { language, setLanguage };
}

/** The translator. `const t = useT()`, then `t("nav.orders")`. */
export function useT(): Translator {
  const { language } = useLanguage();
  return useMemo(() => translatorFor(language), [language]);
}

/**
 * Keeps `<html lang>` in step with the language actually on screen.
 *
 * This was a no-op wrapper, and the gap it left was invisible. Both layouts
 * hard-code `lang="ka"`, which is right for the build — Georgian is the
 * default and the static export cannot know better. `setLanguage` then updated
 * the attribute when somebody pressed the toggle. **But nothing updated it on a
 * page load**, so a person who had chosen English got an English interface
 * inside a document still declaring itself Georgian, on every visit after the
 * one where they switched. A screen reader announced English words with
 * Georgian pronunciation and nobody looking at the screen could tell.
 *
 * There is still no context here — `localStorage` is the store and every hook
 * reads it directly. The component stays because both apps already mount it,
 * because this is the one place that runs on every page regardless of screen,
 * and because a future per-user language from `/me` would belong here.
 */
export function LanguageProvider({ children }: { children: React.ReactNode }) {
  const { language } = useLanguage();

  // In an effect rather than during render: the build has no document, and
  // writing to one during render would be a side effect in the render phase.
  useEffect(() => {
    syncDocumentLanguage(language);
  }, [language]);

  return <>{children}</>;
}
