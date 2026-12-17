import { useEffect, useState } from "react";

export interface DirectSelection { name: string; folder: boolean; overwrite: boolean }
type Status = { state: string; name: string; completed: number; bytes: number; total: number; message?: string };
const endpoint = "/api/v1/file-copies";
const storageKey = "screen-control/direct-copy";

export function useDirectCopy(refresh: () => void) {
  const [job, setJob] = useState(() => sessionStorage.getItem(storageKey));
  const [submitting, setSubmitting] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  useEffect(() => {
    if (!job) return;
    const abort = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const finish = () => { sessionStorage.removeItem(storageKey); setJob(null); refresh(); };
    async function poll() {
      try {
        const res = await fetch(endpoint + "/" + job, { cache: "no-store", signal: abort.signal });
        if (res.status === 404) { setMessage("任务记录已过期，请核对目标目录"); finish(); return; }
        if (!res.ok) throw new Error();
        const s: Status = await res.json();
        if (abort.signal.aborted) return;
        if (s.state === "done" || s.state === "error") {
          setMessage(s.state === "done" ? `已校验并复制 ${s.completed} 个项目` : `已完成 ${s.completed} 个项目 · ${s.message}`);
          finish(); return;
        }
        const percent = s.total > 0 ? ` · ${Math.floor(100 * s.bytes / s.total)}%` : "";
        setMessage(`已完成 ${s.completed} 个项目 · 正在传输 ${s.name || ""}${percent}`);
      } catch {
        if (abort.signal.aborted) return;
        setMessage("暂时无法读取进度，正在重新查询任务");
      }
      if (!abort.signal.aborted) timer = setTimeout(poll, 650);
    }
    void poll();
    return () => { abort.abort(); clearTimeout(timer); };
  }, [job, refresh]);

  async function start(source: string, destination: string, sourceDir: string, destinationDir: string, items: DirectSelection[]) {
    setSubmitting(true); setMessage("正在下发设备间复制任务…");
    try {
      const res = await fetch(endpoint, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ source, destination, sourceDir, destinationDir, items }) });
      if (!res.ok) throw new Error((await res.text()).slice(0, 200));
      const { id } = await res.json() as { id: string };
      sessionStorage.setItem(storageKey, id); setJob(id);
    } finally { setSubmitting(false); }
  }
  async function cancel() {
    if (!job) return;
    try { const res = await fetch(endpoint + "/" + job, { method: "DELETE" }); if (!res.ok) throw new Error(); }
    catch { setMessage("取消结果未知，正在核对任务状态"); }
  }
  return { start, cancel, job, busy: submitting || Boolean(job), message, setMessage };
}
