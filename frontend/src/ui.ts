import { ref, onMounted, onUnmounted } from "vue";
export const notice = ref(""),
  problem = ref(""),
  zone = ref("Asia/Taipei");
export function report(e: unknown) {
  problem.value = e instanceof Error ? e.message : String(e);
}
export async function action(fn: () => Promise<void>, message = "") {
  problem.value = "";
  notice.value = "";
  try {
    await fn();
    notice.value = message;
  } catch (e) {
    report(e);
  }
}
export function polling(fn: () => Promise<void>, ms = 10000) {
  let timer: ReturnType<typeof setTimeout>,
    live = true;
  async function run() {
    if (!live) return;
    try {
      if (!document.hidden) await fn();
    } catch (e) {
      report(e);
    } finally {
      if (live) timer = setTimeout(run, ms);
    }
  }
  onMounted(run);
  onUnmounted(() => {
    live = false;
    clearTimeout(timer);
  });
}
export function date(t: number | null, short = false) {
  return t
    ? new Intl.DateTimeFormat("zh-CN", {
        timeZone: zone.value,
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        ...(short ? {} : { year: "numeric" }),
      }).format(new Date(t * 1000))
    : "—";
}
export function size(n: number) {
  return n < 1048576
    ? (n / 1024).toFixed(0) + " KiB"
    : (n / 1048576).toFixed(1) + " MiB";
}
export function download(name: string, data: unknown) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = name + ".json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export const taskNames: Record<string, string> = {
  queued: "待执行",
  running: "执行中",
  retry: "等待重试",
  success: "已完成",
  failed: "失败",
};
export async function copyText(text: string) {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const box = document.createElement("textarea");
  box.value = text;
  document.body.append(box);
  box.select();
  const ok = document.execCommand("copy");
  box.remove();
  if (!ok) throw new Error("当前浏览器不允许复制，请使用 JSON 导出");
}
