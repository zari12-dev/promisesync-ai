"use client";

import { useCallback, useEffect, useRef, useState } from "react";

interface AsyncState<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
}

/** Load something from the API, with a reload handle and no stale results. */
export function useAsync<T>(load: () => Promise<T>, deps: unknown[]) {
  const [state, setState] = useState<AsyncState<T>>({
    data: null,
    error: null,
    loading: true,
  });
  const [tick, setTick] = useState(0);
  const loadRef = useRef(load);
  loadRef.current = load;

  useEffect(() => {
    let alive = true;
    setState((previous) => ({ ...previous, loading: true }));

    loadRef
      .current()
      .then((data) => {
        if (alive) setState({ data, error: null, loading: false });
      })
      .catch((error: unknown) => {
        if (alive) {
          setState({
            data: null,
            error: error instanceof Error ? error.message : "Something went wrong.",
            loading: false,
          });
        }
      });

    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);

  const reload = useCallback(() => setTick((value) => value + 1), []);
  return { ...state, reload };
}

const REVIEWER_KEY = "promisesync-reviewer";

/**
 * Who is reviewing. There is no auth in this project yet — `decided_by` and
 * `actor` are free-text columns — so the reviewer types their name once and it
 * is remembered in this browser.
 */
export function useReviewer() {
  const [reviewer, setReviewer] = useState("");
  const [ready, setReady] = useState(false);

  useEffect(() => {
    try {
      setReviewer(localStorage.getItem(REVIEWER_KEY) || "");
    } catch {
      /* private mode: stay empty */
    }
    setReady(true);
  }, []);

  const save = useCallback((value: string) => {
    setReviewer(value);
    try {
      localStorage.setItem(REVIEWER_KEY, value);
    } catch {
      /* ignore */
    }
  }, []);

  return { reviewer, setReviewer: save, ready };
}
