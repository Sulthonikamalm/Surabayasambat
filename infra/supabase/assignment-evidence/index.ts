// Deployment injects the SHA-256 digest of the Vercel-only bridge credential.
const tokenDigest = "__EVIDENCE_TOKEN_DIGEST__";
const bucket = "assignment-evidence";
const limit = 3_000_000;
const base = Deno.env.get("SUPABASE_URL") + "/storage/v1";
const serviceKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";

async function authorized(request: Request) {
  const header = request.headers.get("Authorization") ?? "";
  if (!/^Bearer [0-9a-f]{64}$/.test(header)) return false;
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(header.slice(7)));
  const hex = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, "0")).join("");
  let mismatch = 0;
  for (let index = 0; index < hex.length; index++) {
    mismatch |= hex.charCodeAt(index) ^ tokenDigest.charCodeAt(index);
  }
  return mismatch === 0;
}

function storage(path: string, method: string, type?: string, body?: BodyInit) {
  const headers = new Headers({ Authorization: "Bearer " + serviceKey, apikey: serviceKey });
  if (type) headers.set("Content-Type", type);
  return fetch(base + path, { method, headers, body });
}

async function ensureBucket() {
  const lookup = await storage("/bucket/" + bucket, "GET");
  if (lookup.ok) return (await lookup.json()).public === false;
  const create = await storage("/bucket", "POST", "application/json", JSON.stringify({
    id: bucket, name: bucket, public: false, file_size_limit: limit, allowed_mime_types: ["image/jpeg"],
  }));
  if (create.ok) return true;
  const recheck = await storage("/bucket/" + bucket, "GET");
  return recheck.ok && (await recheck.json()).public === false;
}

Deno.serve(async request => {
  if (!serviceKey || !(await authorized(request))) return new Response(null, { status: 401 });
  try {
    if (request.method === "POST") return new Response(null, { status: await ensureBucket() ? 204 : 503 });
    const key = new URL(request.url).searchParams.get("key") ?? "";
    if (!/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(key)) {
      return new Response(null, { status: 400 });
    }
    const object = "/object/" + bucket + "/" + key;
    if (request.method === "PUT") {
      const size = Number(request.headers.get("Content-Length"));
      if (size < 1 || size > limit) return new Response(null, { status: 413 });
      const image = await request.arrayBuffer();
      if (image.byteLength !== size) return new Response(null, { status: 400 });
      if (!(await ensureBucket())) return new Response(null, { status: 503 });
      const upload = await storage(object, "POST", "image/jpeg", image);
      return new Response(null, { status: upload.ok ? 204 : 503 });
    }
    if (request.method === "GET") {
      const image = await storage("/object/authenticated/" + bucket + "/" + key, "GET");
      if (!image.ok) return new Response(null, { status: image.status === 404 ? 404 : 503 });
      return new Response(image.body, { headers: { "Content-Type": "image/jpeg", "Cache-Control": "no-store" } });
    }
    if (request.method === "DELETE") {
      const remove = await storage("/object/" + bucket, "DELETE", "application/json", JSON.stringify({ prefixes: [key] }));
      return new Response(null, { status: remove.ok ? 204 : 503 });
    }
    return new Response(null, { status: 405 });
  } catch {
    return new Response(null, { status: 503 });
  }
});
