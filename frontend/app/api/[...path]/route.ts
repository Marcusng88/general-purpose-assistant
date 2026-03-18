import { NextRequest } from "next/server";

const BACKEND = process.env.BACKEND_URL ?? "http://localhost:8000";

export const dynamic = "force-dynamic";

async function proxy(req: NextRequest, pathSegments: string[]) {
  const path = pathSegments.join("/");

  // Forward all headers except host (which must refer to the upstream)
  const forwardHeaders: Record<string, string> = {};
  req.headers.forEach((value, key) => {
    if (key !== "host") forwardHeaders[key] = value;
  });

  const init: RequestInit & { duplex?: string } = {
    method: req.method,
    headers: forwardHeaders,
  };

  if (req.method !== "GET" && req.method !== "HEAD") {
    init.body = req.body;
    init.duplex = "half"; // required for streaming request body
  }

  const upstream = await fetch(`${BACKEND}/${path}${req.nextUrl.search}`, init);

  // Pass response headers through; ensure SSE headers are set
  const responseHeaders = new Headers();
  upstream.headers.forEach((value, key) => {
    responseHeaders.set(key, value);
  });
  responseHeaders.set("cache-control", "no-cache");
  responseHeaders.set("x-accel-buffering", "no");

  // Return a streaming Response — Next.js will NOT buffer this
  return new Response(upstream.body, {
    status: upstream.status,
    headers: responseHeaders,
  });
}

export async function GET(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> }
) {
  const { path } = await context.params;
  return proxy(req, path);
}

export async function POST(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> }
) {
  const { path } = await context.params;
  return proxy(req, path);
}

export async function PUT(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> }
) {
  const { path } = await context.params;
  return proxy(req, path);
}

export async function DELETE(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> }
) {
  const { path } = await context.params;
  return proxy(req, path);
}
