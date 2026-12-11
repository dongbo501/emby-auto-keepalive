export async function api(path: string, method = "GET", body?: unknown) {
  const res = await fetch("/api/" + path, {
    method,
    headers: { "Content-Type": "application/json", "X-Console-Request": "1" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json();
  if (res.status === 401 && !["setup", "login", "session"].includes(path))
    window.location.reload();
  if (!res.ok)
    throw new Error(typeof data.detail === "string" ? data.detail : "请求失败");
  return data;
}
