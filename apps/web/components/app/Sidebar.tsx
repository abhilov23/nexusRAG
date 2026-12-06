"use client";

import { Suspense } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import {
  Activity,
  Bot,
  CircleHelp,
  GitGraph,
  LayoutDashboard,
  MessageSquareText,
  Plus,
  RefreshCw,
  Settings,
  Trash2,
  X,
} from "lucide-react";
import { NEW_CHAT_EVENT, deleteChatThread, useChatThreads } from "@/lib/chat/history";
import { Logo, NavLink } from "./brand";
import { Avatar, Progress } from "@/components/ui/avatar";
import { useRepositoryStats } from "@/lib/repositories/stats";
import { initials } from "@/app/hooks/useCurrentUser";
import type { CurrentUser } from "@/app/hooks/useCurrentUser";

const NAV = [
  { label: "Workspace", href: "/workspace", icon: <LayoutDashboard size={17} /> },
  { label: "Chat", href: "/chat", icon: <Bot size={17} /> },
  { label: "Graph", href: "/graph", icon: <GitGraph size={17} /> },
  { label: "Evaluations", href: "/evaluations", icon: <Activity size={17} /> },
  { label: "Sync", href: "/sync", icon: <RefreshCw size={17} /> },
  { label: "Settings", href: "/settings", icon: <Settings size={17} /> },
  { label: "Help", href: "/help", icon: <CircleHelp size={17} /> },
];

function Recents({ onNavigate }: { onNavigate: () => void }) {
  const pathname = usePathname();
  const router = useRouter();
  const searchParams = useSearchParams();
  const activeThreadId = pathname === "/chat" ? searchParams.get("thread") : null;
  const threads = useChatThreads().slice(0, 12);
  if (threads.length === 0) return null;
  return (
    <div className="mt-7 flex min-h-0 flex-1 flex-col">
      <p className="mb-2 px-3 font-mono text-[10px] tracking-[0.22em] text-[var(--nx-faint)] uppercase">
        Recent chats
      </p>
      <div className="flex flex-col gap-0.5 overflow-y-auto pr-0.5">
        {threads.map((thread) => {
          const isActive = activeThreadId === thread.id;
          return (
            <div
              key={thread.id}
              className={`group flex w-full min-w-0 items-center gap-1 rounded-lg pr-1 transition-colors ${
                isActive ? "bg-[var(--nx-raised)]" : "hover:bg-[var(--nx-raised)]"
              }`}
            >
              <Link
                href={`/chat?thread=${encodeURIComponent(thread.id)}`}
                onClick={onNavigate}
                title={`${thread.repositoryName} · ${thread.messageCount} message${thread.messageCount === 1 ? "" : "s"}`}
                className="flex min-w-0 flex-1 items-center gap-2.5 px-3 py-2 text-left"
              >
                <MessageSquareText
                  size={14}
                  className={`shrink-0 transition-colors ${
                    isActive
                      ? "text-[var(--nx-ink)]"
                      : "text-[var(--nx-faint)] group-hover:text-[var(--nx-ink)]"
                  }`}
                />
                <span className="min-w-0 flex-1">
                  <span
                    className={`block truncate text-[12.5px] transition-colors ${
                      isActive
                        ? "font-medium text-[var(--nx-ink)]"
                        : "text-[var(--nx-muted)] group-hover:text-[var(--nx-ink)]"
                    }`}
                  >
                    {thread.title}
                  </span>
                  <span className="block truncate font-mono text-[10px] text-[var(--nx-faint)]">
                    {thread.repositoryName}
                  </span>
                </span>
              </Link>
              <button
                type="button"
                aria-label={`Delete chat ${thread.title}`}
                onClick={async (event) => {
                  event.preventDefault();
                  event.stopPropagation();
                  const ok = await deleteChatThread(thread.id);
                  if (ok && isActive) {
                    window.dispatchEvent(new Event(NEW_CHAT_EVENT));
                    router.replace("/chat");
                  }
                }}
                className="grid size-6 shrink-0 place-items-center rounded-md text-[var(--nx-faint)] opacity-0 transition-opacity hover:bg-[var(--nx-surface)] hover:text-[var(--nx-bad)] group-hover:opacity-100 focus-visible:opacity-100"
              >
                <Trash2 size={12} />
              </button>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function Sidebar({
  user,
  open,
  onClose,
}: {
  user: CurrentUser;
  open: boolean;
  onClose: () => void;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const stats = useRepositoryStats();
  const displayName = user?.name?.trim() || user?.email?.split("@")[0] || "Guest";
  const pct = stats.total === 0 ? 0 : Math.round((stats.ready / stats.total) * 100);

  return (
    <>
      <aside
        className={`fixed inset-y-0 left-0 z-40 flex w-[268px] flex-col border-r border-[var(--nx-border)] bg-[var(--nx-bg)] px-4 pb-4 pt-5 transition-transform duration-200 lg:sticky lg:top-0 lg:h-screen lg:translate-x-0 ${
          open ? "translate-x-0" : "-translate-x-full"
        }`}
        aria-label="Primary"
      >
        <div className="flex items-center justify-between px-1">
          <Logo />
          <button
            className="grid size-8 place-items-center rounded-lg text-[var(--nx-muted)] hover:bg-[var(--nx-raised)] hover:text-[var(--nx-ink)] lg:hidden"
            onClick={onClose}
            aria-label="Close menu"
          >
            <X size={18} />
          </button>
        </div>

        <Link
          href="/workspace"
          onClick={onClose}
          className="mt-5 flex items-center gap-2.5 rounded-xl border border-[var(--nx-border)] bg-[var(--nx-surface)] p-2.5 transition-colors hover:border-[var(--nx-border-strong)]"
        >
          <Avatar tone="mint">
            {(user?.workspaceName ?? displayName).slice(0, 2).toUpperCase()}
          </Avatar>
          <span className="min-w-0 flex-1">
            <span className="block truncate text-[12.5px] font-semibold tracking-tight text-[var(--nx-ink)]">
              {user?.workspaceName ?? displayName}
            </span>
            <span className="block font-mono text-[10px] tracking-[0.08em] text-[var(--nx-faint)] uppercase">
              {stats.total} repos · {stats.ready} ready
            </span>
          </span>
        </Link>

        <button
          type="button"
          onClick={() => {
            onClose();
            if (pathname === "/chat") {
              window.dispatchEvent(new Event(NEW_CHAT_EVENT));
            } else {
              router.push("/chat");
            }
          }}
          className="mt-3 inline-flex min-h-10 items-center justify-center gap-2 rounded-xl bg-[var(--nx-signal)] px-4 text-[13px] font-semibold text-[var(--nx-signal-ink)] transition-opacity hover:opacity-85 active:scale-[0.985]"
        >
          <Plus size={15} />
          New chat
        </button>

        <p className="mb-2 mt-7 px-3 font-mono text-[10px] tracking-[0.22em] text-[var(--nx-faint)] uppercase">
          Navigate
        </p>
        <nav className="grid gap-0.5" aria-label="Main navigation">
          {NAV.map((item) => (
            <span key={item.href} onClick={onClose}>
              <NavLink
                href={item.href}
                icon={item.icon}
                label={item.label}
                active={pathname === item.href || pathname.startsWith(`${item.href}/`)}
              />
            </span>
          ))}
        </nav>

        <Suspense fallback={null}>
          <Recents onNavigate={onClose} />
        </Suspense>

        <div className="mt-auto space-y-3 pt-6">
          <div className="rounded-2xl border border-[var(--nx-border)] bg-[var(--nx-surface)] p-4">
            <div className="flex items-center justify-between font-mono text-[10px] tracking-[0.14em] text-[var(--nx-muted)] uppercase">
              <span>Indexed</span>
              <span className="tabular-nums text-[var(--nx-ink)]">
                {stats.ready}/{stats.total} · {pct}%
              </span>
            </div>
            <div className="my-2.5">
              <Progress value={pct} />
            </div>
            <p className="text-[11.5px] leading-relaxed text-[var(--nx-muted)]">
              {stats.total === 0 ? (
                "Connect a repository to begin."
              ) : (
                <>
                  {stats.failed > 0 && (
                    <span className="text-[var(--nx-bad)]">{stats.failed} failed · </span>
                  )}
                  {stats.active > 0 ? (
                    <span className="text-[var(--nx-muted)]">{stats.active} indexing…</span>
                  ) : (
                    <span>Queue idle.</span>
                  )}
                </>
              )}
            </p>
          </div>

          <div className="flex items-center gap-2.5 border-t border-[var(--nx-border)] px-2 pt-3.5">
            <Avatar tone="sand">{initials(user?.name, user?.email)}</Avatar>
            <div className="min-w-0 flex-1">
              <p className="truncate text-[12px] font-semibold text-[var(--nx-ink)]">
                {displayName}
              </p>
              <p className="truncate text-[11px] text-[var(--nx-faint)]">{user?.email || " "}</p>
            </div>
          </div>
        </div>
      </aside>
      {open && (
        <button
          aria-hidden="true"
          tabIndex={-1}
          onClick={onClose}
          className="fixed inset-0 z-30 bg-black/60 lg:hidden"
        />
      )}
    </>
  );
}
