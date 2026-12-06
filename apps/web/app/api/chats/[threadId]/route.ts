import { NextResponse } from "next/server";

import { db } from "@repo/database";
import { getCurrentUser } from "@/lib/auth/current-user";
import { readJsonBody } from "@/lib/security/body";
import { rejectCrossOrigin } from "@/lib/security/csrf";
import { deriveThreadTitle } from "@/lib/chat/title";

export const dynamic = "force-dynamic";

type RouteContext = { params: Promise<{ threadId: string }> };

export async function GET(_request: Request, context: RouteContext): Promise<NextResponse> {
  const user = await getCurrentUser();
  if (!user) {
    return NextResponse.json({ message: "Not authenticated" }, { status: 401 });
  }

  const { threadId } = await context.params;
  const thread = await db.chatThread.findFirst({
    where: { id: threadId, userId: user.id },
    select: {
      id: true,
      title: true,
      repositoryId: true,
      createdAt: true,
      updatedAt: true,
      repository: {
        select: { owner: true, name: true, defaultBranch: true },
      },
      messages: {
        orderBy: { createdAt: "asc" },
        select: {
          id: true,
          role: true,
          content: true,
          sources: true,
          latencyMs: true,
          createdAt: true,
        },
      },
    },
  });

  if (!thread) {
    return NextResponse.json({ message: "Chat thread not found" }, { status: 404 });
  }

  return NextResponse.json({
    thread: {
      id: thread.id,
      title: thread.title,
      repositoryId: thread.repositoryId,
      repositoryName: `${thread.repository.owner} / ${thread.repository.name}`,
      repositoryBranch: thread.repository.defaultBranch ?? "default",
      createdAt: thread.createdAt.toISOString(),
      updatedAt: thread.updatedAt.toISOString(),
      messages: thread.messages.map((message) => ({
        id: message.id,
        role: message.role === "ASSISTANT" ? ("assistant" as const) : ("user" as const),
        text: message.content,
        at: message.createdAt.getTime(),
        sources: Array.isArray(message.sources) ? message.sources : undefined,
        latencyMs: message.latencyMs ?? undefined,
      })),
    },
  });
}

export async function PATCH(request: Request, context: RouteContext): Promise<NextResponse> {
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
  const rawTitle = typeof body.title === "string" ? body.title.trim() : "";
  if (!rawTitle) {
    return NextResponse.json({ message: "title is required" }, { status: 400 });
  }

  const { threadId } = await context.params;
  const title = deriveThreadTitle(rawTitle);
  const updated = await db.chatThread.updateMany({
    where: { id: threadId, userId: user.id },
    data: { title },
  });

  if (updated.count === 0) {
    return NextResponse.json({ message: "Chat thread not found" }, { status: 404 });
  }

  return NextResponse.json({ id: threadId, title });
}

export async function DELETE(request: Request, context: RouteContext): Promise<NextResponse> {
  const csrf = rejectCrossOrigin(request);
  if (csrf) return csrf;

  const user = await getCurrentUser();
  if (!user) {
    return NextResponse.json({ message: "Not authenticated" }, { status: 401 });
  }

  const { threadId } = await context.params;
  const deleted = await db.chatThread.deleteMany({
    where: { id: threadId, userId: user.id },
  });

  if (deleted.count === 0) {
    return NextResponse.json({ message: "Chat thread not found" }, { status: 404 });
  }

  return NextResponse.json({ deleted: true, id: threadId });
}
