import { backendFetch } from "@/lib/backend";

export interface SessionUser {
  id: string;
  email: string;
  name: string;
  image?: string | null;
}

export async function getSessionUser(): Promise<SessionUser | null> {
  try {
    const res = await backendFetch("/api/auth/session");
    if (!res.ok) return null;
    const data = await res.json();
    return (data?.user as SessionUser | undefined) ?? null;
  } catch (err) {
    console.error("getSessionUser error:", err);
    return null;
  }
}

export async function getUserId(): Promise<string | null> {
  try {
    const user = await getSessionUser();
    return user?.id ?? null;
  } catch (err) {
    console.error("getUserId error:", err);
    return null;
  }
}
