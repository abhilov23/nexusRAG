"use client";

import { useEffect, useState } from "react";

export type StoredSource = {
  path: string;
  start_line: number;
  end_line: number;
  symbol: string | null;
};

export type StoredMessage = {
  id: string;
  role: "user" | "assistant";
  text: string;
  at: number;
  sources?: StoredSource[];
  /** End-to-end round-trip of the answer, in ms. */
  latencyMs?: number;
};

/** Fires in the same tab whenever DB chat threads are created, renamed, or deleted. */
export const HISTORY_EVENT = "nexus:history-changed";

/** Fires when the user explicitly requests a blank new chat without navigating away. */
export const NEW_CHAT_EVENT = "nexus:new-chat";

export type ChatThread = {
  id: string;
  title: string;
  repositoryId: string;
  repositoryName: string;
  repositoryBranch: string;
  messageCount: number;
  lastText: string;
  at: number;
  createdAt: string;
  updatedAt: string;
};

export type ChatThreadDetail = {
  id: string;
  title: string;
  repositoryId: string;
  repositoryName: string;
  repositoryBranch: string;
  createdAt: string;
  updatedAt: string;
  messages: StoredMessage[];
};

export function notifyHistoryChanged(): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new Event(HISTORY_EVENT));
}

export async function fetchChatThreads(signal?: AbortSignal): Promise<ChatThread[]> {
  const response = await fetch("/api/chats", {
    method: "GET",
    credentials: "same-origin",
    headers: { Accept: "application/json" },
    cache: "no-store",
    signal,
  });
  if (!response.ok) return [];
  const data = (await response.json().catch(() => ({}))) as { threads?: ChatThread[] };
  return Array.isArray(data.threads) ? data.threads : [];
}

export async function fetchChatThread(
  threadId: string,
  signal?: AbortSignal,
): Promise<ChatThreadDetail | null> {
  const response = await fetch(`/api/chats/${encodeURIComponent(threadId)}`, {
    method: "GET",
    credentials: "same-origin",
    headers: { Accept: "application/json" },
    cache: "no-store",
    signal,
  });
  if (!response.ok) return null;
  const data = (await response.json().catch(() => ({}))) as { thread?: ChatThreadDetail };
  return data.thread ?? null;
}

export async function deleteChatThread(threadId: string): Promise<boolean> {
  const response = await fetch(`/api/chats/${encodeURIComponent(threadId)}`, {
    method: "DELETE",
    credentials: "same-origin",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) return false;
  notifyHistoryChanged();
  return true;
}

/** Persistent DB chat threads, most recently updated first. */
export function useChatThreads(): ChatThread[] {
  const [threads, setThreads] = useState<ChatThread[]>([]);

  useEffect(() => {
    let controller: AbortController | null = null;
    const refresh = () => {
      controller?.abort();
      controller = new AbortController();
      void fetchChatThreads(controller.signal)
        .then((list) => setThreads(list))
        .catch(() => {});
    };

    refresh();
    window.addEventListener(HISTORY_EVENT, refresh);
    return () => {
      controller?.abort();
      window.removeEventListener(HISTORY_EVENT, refresh);
    };
  }, []);

  return threads;
}
