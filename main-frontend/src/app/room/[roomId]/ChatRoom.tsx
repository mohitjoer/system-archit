"use client";

import { useEffect, useState, FormEvent, useRef } from "react";
import { Send } from "lucide-react";
import { UserButton, useUser } from '@/components/auth';
import BackButton from "@/components/backbutton";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import MessageList from "./MessageList";
import type { Message, ChatMessageEvent } from "./types";

function getWsBase(): string {
  const explicit = process.env.NEXT_PUBLIC_WS_URL || process.env.NEXT_PUBLIC_API_URL;
  const fallback =
    typeof window !== "undefined" && window.location.port !== "3000"
      ? window.location.origin
      : "http://localhost:8000";
  const base = explicit || fallback;
  return base.replace(/^https:\/\//, "wss://").replace(/^http:\/\//, "ws://").replace(/\/$/, "");
}

function messageKey(m: Pick<Message, "_id" | "senderId" | "timestamp">): string {
  if (m._id) return String(m._id);
  const ts = typeof m.timestamp === "string" ? m.timestamp : new Date(m.timestamp).toISOString();
  return `${m.senderId}-${ts}`;
}

export default function ChatRoom({ roomId, initialMessages }: { roomId: string; initialMessages: Message[] }) {
  const { user, isLoaded, isSignedIn } = useUser();
  const [messages, setMessages] = useState<Message[]>(initialMessages);
  const [newMessage, setNewMessage] = useState("");
  const [isConnected, setIsConnected] = useState(false);
  const [sending, setSending] = useState(false);
  const [accessError, setAccessError] = useState<string | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const sendingRef = useRef(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  // Auto scroll to bottom when new messages arrive
  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages]);

  // Initialize WebSocket connection
  //
  // The fetch is one-shot websocket auth (a signed room token), not a data
  // fetch: it is aborted on cleanup, and the effect returns a cleanup that
  // closes the socket. These rules target data-loading effects and fire on
  // any fetch or subscription inside a useEffect.
  // react-doctor-disable-next-line -- false positive, see above
  useEffect(() => {
    if (!roomId || !isSignedIn || !user?.id) return;

    let cancelled = false;
    let ws: WebSocket | null = null;
    const abort = new AbortController();

    // The websocket server authorises via a signed room token that the app
    // issues only to participants of this job.
    const connect = async () => {
      let token: string;
      try {
        const res = await fetch(`/api/room/${roomId}/socket-token`, {
          signal: abort.signal,
          credentials: "include",
        });
        if (!res.ok) {
          if (cancelled) return;
          setAccessError(
            res.status === 403
              ? "You do not have access to this chat."
              : "Sign in again to join this chat."
          );
          return;
        }
        const data = (await res.json()) as { token?: string };
        token = String(data.token ?? "");
        if (!token) {
          if (!cancelled) setAccessError("Could not verify access to this chat.");
          return;
        }
      } catch (err) {
        if (cancelled || (err as Error).name === "AbortError") return;
        setAccessError("Could not verify access to this chat.");
        return;
      }

      if (cancelled) return;

      const wsBase = getWsBase();
      ws = new WebSocket(`${wsBase}/ws/room/${encodeURIComponent(roomId)}?token=${encodeURIComponent(token)}`);
      wsRef.current = ws;

      ws.onopen = () => {
        setIsConnected(true);
      };

      ws.onclose = (event) => {
        setIsConnected(false);
        if (event.code === 4401 || event.code === 4403) {
          setAccessError("You do not have access to this chat.");
        }
      };

      ws.onerror = () => {
        // onclose will follow; keep UI state consistent
        setIsConnected(false);
      };

      ws.onmessage = (event) => {
        let data: unknown;
        try {
          data = JSON.parse(String(event.data));
        } catch {
          return;
        }
        if (!data || typeof data !== "object") return;
        const payload = data as Partial<ChatMessageEvent> & { type?: string };

        if (payload.type === "roomJoined") {
          setIsConnected(true);
          return;
        }

        if (payload.type === "roomError") {
          setAccessError("You do not have access to this chat.");
          return;
        }

        if (payload.type === "chatMessage") {
          const incoming: Message = {
            _id: payload._id || `${payload.senderId ?? ""}-${payload.timestamp ?? new Date().toISOString()}`,
            senderId: String(payload.senderId ?? ""),
            senderName: payload.senderName,
            role: String(payload.role ?? "user"),
            message: String(payload.message ?? ""),
            timestamp: payload.timestamp ?? new Date().toISOString(),
            socketId: payload.socketId,
          };

          setMessages((prev) => {
            const key = messageKey(incoming);
            const exists = prev.some((msg) => messageKey(msg) === key);
            return exists ? prev : [...prev, incoming];
          });
        }
      };
    };

    connect();

    // Cleanup on unmount
    return () => {
      cancelled = true;
      abort.abort();
      ws?.close();
      wsRef.current = null;
    };
  }, [roomId, isSignedIn, user?.id]);

  const handleSendMessage = async (e: FormEvent) => {
    e.preventDefault();
    if (sendingRef.current) return;
    if (!newMessage.trim() || !user?.id) return;
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return;

    sendingRef.current = true;
    setSending(true);

    const trimmed = newMessage.trim();
    console.log("Sending message:", { roomId, message: trimmed });

    try {
      // FastAPI's WebSocket endpoint persists the message to the database and broadcasts it.
      ws.send(JSON.stringify({ type: "chatMessage", message: trimmed }));
      setNewMessage("");
    } catch (error) {
      console.error("Error sending message:", error);
    } finally {
      sendingRef.current = false;
      setSending(false);
    }
  };

  if (!isLoaded) {
    return (
      <div className="flex h-dvh items-center justify-center bg-canvas">
        <p className="text-sm text-muted-foreground">Loading…</p>
      </div>
    );
  }

  if (!user) {
    return (
      <div className="flex h-dvh items-center justify-center bg-canvas px-5">
        <div className="max-w-sm text-center">
          <h1 className="text-lg font-semibold text-ink">Sign in to open this chat</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            Conversations are private to the two people working on the project.
          </p>
        </div>
      </div>
    );
  }

  if (accessError) {
    return (
      <div className="flex h-dvh items-center justify-center bg-canvas px-5">
        <div className="max-w-sm text-center">
          <h1 className="text-lg font-semibold text-ink">Chat unavailable</h1>
          <p className="mt-2 text-sm text-muted-foreground">{accessError}</p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-dvh flex-col bg-canvas">
      <header className="flex h-16 shrink-0 items-center justify-between gap-4 border-b border-hairline bg-card px-4 sm:px-6">
        <div className="flex min-w-0 items-center gap-3">
          <BackButton />
          <div className="min-w-0">
            <h1 className="truncate text-sm font-semibold tracking-tight text-ink">Project chat</h1>
            <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <span
                className={`size-1.5 rounded-full ${isConnected ? "bg-emerald-500" : "bg-destructive"}`}
                aria-hidden
              />
              {isConnected ? "Connected" : "Reconnecting…"}
            </p>
          </div>
        </div>
        <UserButton />
      </header>

      <MessageList
        messages={messages}
        currentUserId={user?.id}
        messagesEndRef={messagesEndRef}
      />

      <form
        onSubmit={handleSendMessage}
        className="flex shrink-0 items-center gap-2 border-t border-hairline bg-card px-4 py-3 sm:px-6"
      >
        <Input
          value={newMessage}
          onChange={(e) => setNewMessage(e.target.value)}
          placeholder={isConnected ? "Write a message" : "Connecting…"}
          disabled={!user?.id || !isConnected}
          aria-label="Message"
        />
        <Button type="submit" size="icon" disabled={sending || !newMessage.trim() || !isConnected}>
          <Send className="size-4" aria-hidden />
          <span className="sr-only">Send</span>
        </Button>
      </form>
    </div>
  );
}
