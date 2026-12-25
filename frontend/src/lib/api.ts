import type {
  CartSnapshot,
  DietType,
  OrderRecord,
  ToolCallTrace,
  UserProfile,
} from "./types";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

export class ApiError extends Error {
  status: number;
  errorCode?: string;

  constructor(message: string, status: number, errorCode?: string) {
    super(message);
    this.status = status;
    this.errorCode = errorCode;
  }
}

async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null
): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const resp = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });
  const text = await resp.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { message: text };
    }
  }
  if (!resp.ok) {
    const errObj = (data && typeof data === "object" ? data : {}) as {
      message?: string;
      detail?: string;
      error_code?: string;
    };
    throw new ApiError(
      errObj.message || errObj.detail || `Request failed (${resp.status})`,
      resp.status,
      errObj.error_code
    );
  }
  return data as T;
}

export async function signup(payload: {
  email: string;
  password: string;
  name?: string;
  diet: DietType;
  allergens: string[];
  city: string;
  budget?: number | null;
}): Promise<{ token: string; user: UserProfile }> {
  return apiRequest("/api/auth/signup", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function login(payload: {
  email: string;
  password: string;
}): Promise<{ token: string; user: UserProfile }> {
  return apiRequest("/api/auth/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function createDemoToken(payload: {
  diet: DietType;
  allergens: string[];
  city: string;
  budget: number | null;
}): Promise<{ token: string }> {
  return apiRequest("/api/eval/token", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getProfile(token: string): Promise<UserProfile> {
  return apiRequest("/api/profile", { method: "GET" }, token);
}

export async function updateProfile(
  token: string,
  payload: {
    name?: string;
    diet?: DietType;
    allergens?: string[];
    city?: string;
    budget?: number | null;
  }
): Promise<UserProfile> {
  return apiRequest(
    "/api/profile",
    { method: "PATCH", body: JSON.stringify(payload) },
    token
  );
}

export async function fetchCart(token: string): Promise<CartSnapshot> {
  return apiRequest("/api/cart", { method: "GET" }, token);
}

export async function updateCartItemQty(
  token: string,
  dishId: string,
  quantity: number
): Promise<CartSnapshot> {
  return apiRequest(
    `/api/cart/items/${encodeURIComponent(dishId)}`,
    { method: "PATCH", body: JSON.stringify({ quantity }) },
    token
  );
}

export async function removeCartItem(
  token: string,
  dishId: string
): Promise<CartSnapshot> {
  return apiRequest(
    `/api/cart/items/${encodeURIComponent(dishId)}`,
    { method: "DELETE" },
    token
  );
}

export async function clearCart(token: string): Promise<CartSnapshot> {
  return apiRequest("/api/cart", { method: "DELETE" }, token);
}

export async function fetchOrders(
  token: string
): Promise<{ count: number; orders: OrderRecord[] }> {
  return apiRequest("/api/orders", { method: "GET" }, token);
}

export async function cancelOrder(
  token: string,
  orderId: string
): Promise<OrderRecord> {
  return apiRequest(
    `/api/orders/${encodeURIComponent(orderId)}/cancel`,
    { method: "POST" },
    token
  );
}

export async function previewOrder(
  token: string
): Promise<CartSnapshot & { confirmation_id: string; expires_at: string }> {
  return apiRequest("/api/orders/preview", { method: "POST" }, token);
}

export async function placeOrder(
  token: string,
  confirmationId: string,
  highValueConfirmed: boolean
): Promise<OrderRecord> {
  return apiRequest(
    "/api/orders",
    {
      method: "POST",
      body: JSON.stringify({
        confirmation_id: confirmationId,
        high_value_confirmed: highValueConfirmed,
      }),
    },
    token
  );
}

/**
 * Strip <restaurant_data>...</restaurant_data> delimiters for clean UI rendering.
 */
export function stripRestaurantDataTags(text: string | null | undefined): string {
  if (!text) return "";
  return text.replace(/<\/?restaurant_data>/gi, "").trim();
}

interface ParsedSseEvent {
  event: string;
  data: string;
}

function parseSseBuffer(buffer: string): {
  events: ParsedSseEvent[];
  remainder: string;
} {
  const events: ParsedSseEvent[] = [];
  const normalized = buffer.replace(/\r\n/g, "\n");
  const blocks = normalized.split("\n\n");
  const remainder = blocks.pop() ?? "";

  for (const block of blocks) {
    if (!block.trim()) continue;
    let eventName = "message";
    const dataLines: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith(":")) continue; // heartbeat comment
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trimStart());
      }
    }
    if (dataLines.length > 0) {
      events.push({ event: eventName, data: dataLines.join("\n") });
    }
  }

  return { events, remainder };
}

export interface ChatStreamHandlers {
  onToolCall: (trace: ToolCallTrace) => void;
  onToolResult: (trace: ToolCallTrace) => void;
  onTextDelta: (delta: string) => void;
  onCartUpdated: (cart: CartSnapshot) => void;
  onOrderUpdated: (order: OrderRecord) => void;
  onDone: (finalText: string) => void;
  onError: (message: string, errorCode?: string) => void;
}

export async function streamChat(
  token: string,
  payload: {
    message: string;
    history: Array<{ role: "user" | "assistant"; content: string }>;
  },
  handlers: ChatStreamHandlers,
  signal?: AbortSignal
): Promise<void> {
  const resp = await fetch(`${API_BASE}/api/chat`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify(payload),
    signal,
  });

  if (!resp.ok) {
    const text = await resp.text();
    let msg = `Chat request failed (${resp.status})`;
    let code: string | undefined;
    try {
      const parsed = JSON.parse(text) as { message?: string; error_code?: string };
      if (parsed.message) msg = parsed.message;
      code = parsed.error_code;
    } catch {
      if (text) msg = text;
    }
    handlers.onError(msg, code);
    return;
  }

  if (!resp.body) {
    handlers.onError("Streaming body unavailable in this browser.");
    return;
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const { events, remainder } = parseSseBuffer(buffer);
    buffer = remainder;

    for (const evt of events) {
      let data: Record<string, unknown> = {};
      try {
        data = JSON.parse(evt.data) as Record<string, unknown>;
      } catch {
        continue;
      }
      switch (evt.event) {
        case "tool_call":
          handlers.onToolCall({
            id: String(data.id ?? crypto.randomUUID()),
            name: String(data.name ?? "tool"),
            args: (data.args as Record<string, unknown>) ?? {},
            status: "running",
            source: data.source === "rest" ? "rest" : "mcp",
          });
          break;
        case "tool_result":
          handlers.onToolResult({
            id: String(data.id ?? ""),
            name: String(data.name ?? "tool"),
            args: (data.args as Record<string, unknown>) ?? {},
            status: data.status === "error" ? "error" : "ok",
            source: data.source === "rest" ? "rest" : "mcp",
            result: data.result,
          });
          break;
        case "text":
          if (typeof data.delta === "string") {
            handlers.onTextDelta(data.delta);
          }
          break;
        case "cart_updated":
          if (data.cart) {
            handlers.onCartUpdated(data.cart as CartSnapshot);
          }
          break;
        case "order_updated":
          if (data.order) {
            handlers.onOrderUpdated(data.order as OrderRecord);
          }
          break;
        case "done":
          handlers.onDone(typeof data.text === "string" ? data.text : "");
          break;
        case "error":
          handlers.onError(
            String(data.message ?? "Streaming error"),
            typeof data.error_code === "string" ? data.error_code : undefined
          );
          break;
        default:
          break;
      }
    }
  }
}

export async function streamOrderStatus(
  token: string,
  orderId: string,
  onOrder: (order: OrderRecord) => void,
  onError: (message: string) => void,
  signal?: AbortSignal
): Promise<void> {
  const resp = await fetch(
    `${API_BASE}/api/orders/${encodeURIComponent(orderId)}/stream`,
    {
      method: "GET",
      headers: {
        Accept: "text/event-stream",
        Authorization: `Bearer ${token}`,
      },
      signal,
    }
  );

  if (!resp.ok || !resp.body) {
    onError(`Could not stream order ${orderId} (${resp.status}).`);
    return;
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const { events, remainder } = parseSseBuffer(buffer);
    buffer = remainder;

    for (const evt of events) {
      if (evt.event === "status") {
        try {
          const parsed = JSON.parse(evt.data) as OrderRecord;
          onOrder(parsed);
        } catch {
          // ignore malformed heartbeat chunk
        }
      } else if (evt.event === "error") {
        try {
          const parsed = JSON.parse(evt.data) as { message?: string };
          onError(parsed.message || "Order stream error.");
        } catch {
          onError("Order stream error.");
        }
      }
    }
  }
}
