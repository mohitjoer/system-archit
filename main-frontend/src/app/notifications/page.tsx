import { redirect } from "next/navigation";
import { backendFetch } from "@/lib/backend";
import NotificationsContent from "./NotificationsContent";

export const dynamic = "force-dynamic";

export interface NotificationItem {
  notificationId: string;
  type: string;
  title: string;
  message: string;
  link?: string;
  read: boolean;
  createdAt: string;
}

export default async function NotificationsPage() {
  const res = await backendFetch("/api/notifications");
  if (res.status === 401) redirect("/sign-in?redirect=/notifications");

  const data = await res.json();
  return <NotificationsContent initialNotifications={(data.data ?? []) as NotificationItem[]} />;
}
