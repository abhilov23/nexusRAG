import { NextResponse } from "next/server";

import { db } from "@repo/database";
import { getCurrentUser } from "@/lib/auth/current-user";
import { deriveThreadTitle } from "@/lib/chat/title";
import { readJsonBody } from "@/lib/security/body";
import { rejectCrossOrigin } from "@/lib/security/csrf";

export const dynamic = "force-dynamic";

export async function GET(): Promise<NextResponse> {
  const user = await getCurrentUser();
  if (!user) {
    return NextResponse.json({ message: "Not authenticated" }, { status: 401 });
  }

  const threads = await db.chatThread.findMany({
    where: { userId: user.id },
    orderBy: { updatedAt: "desc" },
    take: 50,
    select: {
      id: true,
      title: true,
      repositoryId: true,
      createdAt: true,
      updatedAt: true,
      repository: {
        select: { owner: true, name: true, defaultBranch: true },
      },
      _count: { select: { messages: true } },
      messages: {
        orderBy: { createdAt: "desc" },
        take: 1,
        select: { role: true, content: true, createdAt: true },
      },
    },
  });

  return NextResponse.json({
    threads: threads.map((thread) => {
      const latest = thread.messages[0];
      return {
        id: thread.id,
        title: thread.title,
        repositoryId: thread.repositoryId,
        repositoryName: `${thread.repository.owner} / ${thread.repository.name}`,
        repositoryBranch: thread.repository.defaultBranch ?? "default",
        messageCount: thread._count.messages,
        lastText: latest?.content ?? "",
        at: (latest?.createdAt ?? thread.updatedAt).getTime(),
        createdAt: thread.createdAt.toISOString(),
        updatedAt: thread.updatedAt.toISOString(),
      };
    }),
  });
}

export async function POST(request: Request): Promise<NextResponse> {
  const csrf = rejectCrossOrigin(request);
  if (csrf) return csrf;

  const user = await getCurrentUser();
  if (!user) {
    return NextResponse.json({ message: "Not authenticated" }, { status: 401 });
  }

  const parsed = await readJsonBody(request);
  if (!parsed.ok) return parsed.response;

  const body =
    parsed.value !== null && typeof parsed.value === "object" && !Array.isArray(parsed.value)
      ? (parsed.value as Record<string, unknown>)
      : {};

  const repositoryId = typeof body.repositoryId === "string" ? body.repositoryId.trim() : "";
  if (!repositoryId) {
    return NextResponse.json({ message: "repositoryId is required" }, { status: 400 });
  }

  const repo = await db.repository.findFirst({
    where: { id: repositoryId, userId: user.id },
    select: { id: true, owner: true, name: true, defaultBranch: true },
  });
  if (!repo) {
    return NextResponse.json({ message: "Repository not found" }, { status: 404 });
  }

  const title =
    typeof body.title === "string" && body.title.trim()
      ? deriveThreadTitle(body.title)
      : "New chat";

  const created = await db.chatThread.create({
    data: {
      userId: user.id,
      repositoryId: repo.id,
      title,
    },
    select: {
      id: true,
      title: true,
      repositoryId: true,
      createdAt: true,
      updatedAt: true,
    },
  });

  return NextResponse.json(
    {
      thread: {
        id: created.id,
        title: created.title,
        repositoryId: created.repositoryId,
        repositoryName: `${repo.owner} / ${repo.name}`,
        repositoryBranch: repo.defaultBranch ?? "default",
        messageCount: 0,
        lastText: "",
        at: created.updatedAt.getTime(),
        createdAt: created.createdAt.toISOString(),
        updatedAt: created.updatedAt.toISOString(),
      },
    },
    { status: 201 },
  );
}
