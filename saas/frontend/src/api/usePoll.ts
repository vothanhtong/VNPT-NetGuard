import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./client";

/** Lấy dữ liệu và tự làm mới định kỳ; tạm dừng khi tab bị ẩn để giảm tải server. */
export function usePoll<T>(path: string, intervalMs = 10000) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const alive = useRef(true);

  const reload = useCallback(async () => {
    try {
      const d = await api<T>(path);
      if (alive.current) {
        setData(d);
        setError(null);
      }
    } catch (e) {
      if (alive.current) setError((e as Error).message);
    }
  }, [path]);

  useEffect(() => {
    alive.current = true;
    reload();
    const id = setInterval(() => document.visibilityState === "visible" && reload(), intervalMs);
    return () => {
      alive.current = false;
      clearInterval(id);
    };
  }, [reload, intervalMs]);

  return { data, error, reload };
}
