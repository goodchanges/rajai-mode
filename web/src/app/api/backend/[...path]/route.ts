const allowed = new Set(["meetings", "users", "public-config", "uploads"]);

async function forward(request: Request, context: RouteContext<"/api/backend/[...path]">) {
  const { path } = await context.params;
  if (
    !allowed.has(path[0]) ||
    path.some((part) => !part || part === "." || part === ".." || /[/\\]/.test(part))
  ) {
    return Response.json({ detail: "Not found" }, { status: 404 });
  }

  const base = process.env.BACKEND_URL?.replace(/\/+$/, "");
  const key = process.env.API_KEY;
  if (!base || key === undefined) {
    return Response.json({ detail: "Backend is not configured" }, { status: 503 });
  }

  const query = new URL(request.url).search;
  const url = `${base}/${path.map(encodeURIComponent).join("/")}${query}`;
  const { method } = request;
  const body = method === "GET" || method === "HEAD" ? undefined : await request.text();

  try {
    const response = await fetch(url, {
      method,
      body: body || undefined,
      headers: { "Content-Type": "application/json", "X-API-Key": key },
      cache: "no-store",
      // Never forward the key to a redirect target.
      redirect: "manual",
    });
    return new Response(response.body, {
      status: response.status,
      headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
    });
  } catch {
    return Response.json({ detail: "Backend unavailable" }, { status: 502 });
  }
}

export { forward as GET, forward as POST, forward as PUT, forward as DELETE };
