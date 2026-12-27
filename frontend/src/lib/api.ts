import type {
  CartState,
  DietType,
  GroupCartState,
  MenuDish,
  OrderState,
  RestaurantSummary,
  UserProfile,
} from "../types";

const API_BASE = (
  (import.meta as unknown as { env?: { VITE_API_BASE_URL?: string } }).env?.VITE_API_BASE_URL || ""
).replace(/\/$/, "");

export class ApiError extends Error {
  status: number;
  code?: string;

  constructor(message: string, status: number, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null
): Promise<T> {
  const headers = new Headers(options.headers);
  if (!headers.has("Content-Type") && options.body) {
    headers.set("Content-Type", "application/json");
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const res = await fetch(`${API_BASE}${path}`, { ...options, headers });
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    let code: string | undefined;
    try {
      const data = await res.json();
      if (typeof data?.detail === "string") {
        msg = data.detail;
      } else if (data?.detail?.message) {
        msg = data.detail.message;
        code = data.detail.code;
      }
    } catch {
      // ignore json parse failure
    }
    throw new ApiError(msg, res.status, code);
  }
  return (await res.json()) as T;
}

// ---------------------------------------------------------------------------
// Auth & Profile
// ---------------------------------------------------------------------------

export async function login(
  email: string,
  password: string
): Promise<{ token: string; user: UserProfile }> {
  return apiFetch("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

export async function signup(payload: {
  email: string;
  password: string;
  name: string;
  city: string;
  address: string;
  diet: DietType;
  allergens: string[];
  default_budget: number;
}): Promise<{ token: string; user: UserProfile }> {
  return apiFetch("/api/auth/signup", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function createDemoToken(payload: {
  diet: DietType;
  allergens: string[];
  city: string;
  budget: number;
}): Promise<{ token: string }> {
  return apiFetch("/api/eval/token", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getMe(token: string): Promise<UserProfile> {
  return apiFetch("/api/auth/me", { method: "GET" }, token);
}

export async function updateProfile(
  token: string,
  payload: Partial<
    Pick<UserProfile, "name" | "city" | "address" | "diet" | "allergens" | "default_budget">
  >
): Promise<UserProfile> {
  return apiFetch(
    "/api/auth/profile",
    {
      method: "PUT",
      body: JSON.stringify(payload),
    },
    token
  );
}

// ---------------------------------------------------------------------------
// Cart, Menu & Orders
// ---------------------------------------------------------------------------

export async function getCart(token: string): Promise<CartState> {
  return apiFetch("/api/cart", { method: "GET" }, token);
}

export async function addCartItem(
  token: string,
  dish_id: string,
  quantity: number,
  replace_cart = false
): Promise<CartState> {
  return apiFetch(
    "/api/cart/items",
    {
      method: "POST",
      body: JSON.stringify({ dish_id, quantity, replace_cart }),
    },
    token
  );
}

export async function clearCart(token: string): Promise<CartState> {
  return apiFetch("/api/cart", { method: "DELETE" }, token);
}

export async function listOrders(
  token: string
): Promise<{ count: number; orders: OrderState[] }> {
  return apiFetch("/api/orders", { method: "GET" }, token);
}

export async function cancelOrder(
  token: string,
  orderId: string
): Promise<OrderState> {
  return apiFetch(`/api/orders/${orderId}/cancel`, { method: "POST" }, token);
}

export async function getRestaurantMenu(
  token: string,
  restaurantId: string
): Promise<{ restaurant: RestaurantSummary; dishes: MenuDish[] }> {
  return apiFetch(`/api/restaurants/${restaurantId}/menu`, { method: "GET" }, token);
}

// ---------------------------------------------------------------------------
// Group Cart
// ---------------------------------------------------------------------------

export async function createGroupCart(
  token: string,
  restaurantId: string
): Promise<GroupCartState> {
  return apiFetch(
    "/api/group-cart",
    {
      method: "POST",
      body: JSON.stringify({ restaurant_id: restaurantId }),
    },
    token
  );
}

export async function getGroupCart(
  token: string,
  code: string
): Promise<GroupCartState> {
  return apiFetch(`/api/group-cart/${encodeURIComponent(code)}`, { method: "GET" }, token);
}

export async function joinGroupCart(
  token: string,
  code: string
): Promise<GroupCartState> {
  return apiFetch(`/api/group-cart/${encodeURIComponent(code)}/join`, { method: "POST" }, token);
}

export async function addGroupCartItem(
  token: string,
  code: string,
  dishId: string,
  quantity = 1
): Promise<GroupCartState> {
  return apiFetch(
    `/api/group-cart/${encodeURIComponent(code)}/items`,
    {
      method: "POST",
      body: JSON.stringify({ dish_id: dishId, quantity }),
    },
    token
  );
}

export async function setGroupCartReady(
  token: string,
  code: string,
  ready: boolean
): Promise<GroupCartState> {
  return apiFetch(
    `/api/group-cart/${encodeURIComponent(code)}/ready`,
    {
      method: "POST",
      body: JSON.stringify({ ready }),
    },
    token
  );
}

export async function syncGroupCartToCart(
  token: string,
  code: string
): Promise<CartState> {
  return apiFetch(
    `/api/group-cart/${encodeURIComponent(code)}/sync-to-cart`,
    { method: "POST" },
    token
  );
}

// ---------------------------------------------------------------------------
// SSE Helpers (Chat Streaming & Order Status Tracking)
// ---------------------------------------------------------------------------

export interface ChatStreamHandlers {
  onToolStart?: (data: { tool: string; input: unknown }) => void;
  onToolEnd?: (data: { tool: string; output: unknown }) => void;
  onToken?: (data: { text: string }) => void;
  onCartUpdate?: (cart: CartState) => void;
  onOrderUpdate?: (order: OrderState) => void;
  onDone?: (data: {
    thread_id: string;
    reply: string;
    usage: { input_tokens: number; output_tokens: number };
  }) => void;
  onError?: (message: string) => void;
}

async function consumeSseResponse(
  response: Response,
  onEvent: (eventName: string, data: unknown) => void
): Promise<void> {
  if (!response.body) {
    throw new Error("Streaming response body is empty.");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let sepIndex = buffer.indexOf("\n\n");
    while (sepIndex !== -1) {
      const block = buffer.slice(0, sepIndex);
      buffer = buffer.slice(sepIndex + 2);
      sepIndex = buffer.indexOf("\n\n");

      let eventName = "message";
      const dataLines: string[] = [];
      for (const rawLine of block.split("\n")) {
        const line = rawLine.trimEnd();
        if (!line || line.startsWith(":")) continue;
        if (line.startsWith("event:")) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          dataLines.push(line.slice(5).trim());
        }
      }
      if (dataLines.length > 0) {
        const joined = dataLines.join("\n");
        try {
          onEvent(eventName, JSON.parse(joined));
        } catch {
          onEvent(eventName, joined);
        }
      }
    }
  }
}

export async function streamChat(
  token: string,
  message: string,
  threadId: string,
  handlers: ChatStreamHandlers,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      Accept: "text/event-stream",
    },
    body: JSON.stringify({ message, thread_id: threadId }),
    signal,
  });

  if (!res.ok) {
    const errText = await res.text();
    throw new ApiError(errText || `Chat stream failed (${res.status})`, res.status);
  }

  await consumeSseResponse(res, (eventName, data) => {
    switch (eventName) {
      case "tool_start":
        handlers.onToolStart?.(data as { tool: string; input: unknown });
        break;
      case "tool_end":
        handlers.onToolEnd?.(data as { tool: string; output: unknown });
        break;
      case "token":
        handlers.onToken?.(data as { text: string });
        break;
      case "cart_update":
        handlers.onCartUpdate?.(data as CartState);
        break;
      case "order_update":
        handlers.onOrderUpdate?.(data as OrderState);
        break;
      case "done":
        handlers.onDone?.(
          data as {
            thread_id: string;
            reply: string;
            usage: { input_tokens: number; output_tokens: number };
          }
        );
        break;
      case "error":
        handlers.onError?.(
          typeof (data as { message?: string })?.message === "string"
            ? (data as { message: string }).message
            : "Unknown streaming error"
        );
        break;
    }
  });
}

export async function streamOrderStatus(
  token: string,
  orderId: string,
  onStatus: (evt: {
    order_id: string;
    restaurant_id: string;
    status: OrderState["status"];
    eta_minutes: number;
    updated_at: string;
  }) => void,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/orders/${encodeURIComponent(orderId)}/stream`, {
    method: "GET",
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "text/event-stream",
    },
    signal,
  });

  if (!res.ok) return;

  await consumeSseResponse(res, (eventName, data) => {
    if (eventName === "status" && data && typeof data === "object") {
      onStatus(
        data as {
          order_id: string;
          restaurant_id: string;
          status: OrderState["status"];
          eta_minutes: number;
          updated_at: string;
        }
      );
    }
  });
}
