import { notFound, redirect } from "next/navigation";
import { backendFetch } from "@/lib/backend";
import ChatRoom from "./ChatRoom";
import type { Message } from "./types";

export const dynamic = "force-dynamic";

function ChatUnavailable() {
  return (
    <div className="flex h-dvh items-center justify-center bg-canvas px-5">
      <div className="max-w-sm text-center">
        <h1 className="text-lg font-semibold text-ink">Chat is temporarily unavailable</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          We could not reach the chat service. Please try again shortly.
        </p>
      </div>
    </div>
  );
}

export default async function RoomPage({ params }: { params: Promise<{ roomId: string }> }) {
  const { roomId } = await params;

  let res: Response;
  try {
    res = await backendFetch(`/api/room/${roomId}`);
  } catch (err) {
    console.error("Chat service unavailable:", err);
    return <ChatUnavailable />;
  }

  if (res.status === 401) redirect(`/sign-in?redirect=/room/${roomId}`);
  if (res.status === 503) return <ChatUnavailable />;
  if (res.status === 403 || res.status === 404) notFound();
  if (!res.ok) {
    if (res.status >= 500) return <ChatUnavailable />;
    notFound();
  }

  const room = (await res.json()) as {
    messages?: Array<{
      _id?: unknown;
      senderId?: string;
      role?: string;
      message?: string;
      timestamp?: string | null;
    }>;
  };

  const initialMessages: Message[] = (room.messages ?? []).map((m, i) => ({
    _id: String(m._id ?? i),
    senderId: String(m.senderId ?? ""),
    role: String(m.role ?? "user"),
    message: String(m.message ?? ""),
    // Deterministic fallback avoids SSR/client hydration mismatch
    timestamp: m.timestamp ?? new Date(0).toISOString(),
  }));

  return <ChatRoom roomId={roomId} initialMessages={initialMessages} />;
}
