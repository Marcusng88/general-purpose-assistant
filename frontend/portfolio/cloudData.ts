export const description =
  "Sync messages, text files, reminders and job history. Scheduled jobs still run on this device.";
const keys = [
  "nexus.public.v1.thread",
  "nexus.public.v1.files",
  "nexus.public.v1.jobs",
  "nexus.public.v1.history",
];
export async function capture() {
  return Object.fromEntries(keys.map((k) => [k, localStorage.getItem(k)]));
}
export async function apply(data: Record<string, string | null>) {
  const old = await capture();
  function put(items: Record<string, string | null>) {
    for (const k of keys) {
      const value = items[k];
      if (typeof value === "string") localStorage.setItem(k, value);
      else localStorage.removeItem(k);
    }
  }
  try {
    put(data);
  } catch (error) {
    put(old);
    throw error;
  }
}
