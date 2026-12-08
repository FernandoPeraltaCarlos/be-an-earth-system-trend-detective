"use client";

import { useEffect, useState } from "react";
import { loadDataset } from "@/lib/api";
import type { DataProvider, DatasetInfo } from "@/lib/trend-types";

/** Dataset coverage for a provider (dates, seasonality), or null while loading or unavailable. */
export function useDataset(provider: DataProvider): DatasetInfo | null {
  const [info, setInfo] = useState<{ provider: DataProvider; data: DatasetInfo } | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    void loadDataset(provider, controller.signal)
      .then(data => { if (!controller.signal.aborted) setInfo({ provider, data }); })
      .catch(() => undefined);   // the panels show dataset errors themselves
    return () => controller.abort();
  }, [provider]);
  return info?.provider === provider ? info.data : null;
}
