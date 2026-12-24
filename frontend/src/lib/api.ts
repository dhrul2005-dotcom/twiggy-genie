export type DietType = "veg" | "jain" | "eggetarian" | "nonveg";

export interface UserProfile {
  id: string;
  email: string;
  name: string;
  city: string;
  address: string | null;
  lat: number;
  lng: number;
  diet: DietType;
  allergens: string[];
  budget: number;
  is_eval: boolean;
}

export interface CartItem {
  dish_id: string;
  name: string;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  unit_price: number;
  quantity: number;
  line_total: number;
}

export interface CartData {
  restaurant: { id: string; name: string; city: string; is_open: boolean } | null;
  items: CartItem[];
  item_count: number;
  total_amount: number;
  eta_minutes: number | null;
  distance_km: number | null;
  budget: number;
  budget_exceeded: boolean;
  requires_high_value_confirm: boolean;
  safety_issues: { dish_id: string; code: string; message: string }[];
}

export interface PreviewData extends CartData {
  confirmation_id: string;
  expires_at: string;
  expires_in_seconds: number;
  warnings: string[];
  delivery_address: string | null;
}

export interface OrderData {
  id: string;
  status: string;
  restaurant: { id: string; name: string; city: string };
  total_amount: number;
  eta_minutes: number;
  delivery_address: string;
  items: {
    dish_id: string;
    name: string;
    unit_price: number;
    quantity: number;
    line_total: number;
  }[];
  can_cancel: boolean;
  created_at: string;
  updated_at: string;
}

export interface ToolCallTrace {
  tool: string;
  args: Record<string, unknown>;
  status: "ok" | "blocked" | "error";
  result: Record<string, unknown>;
}

export interface ChatTurn {
  role: "user" | "assistant";
  content: string;
  tool_calls?: ToolCallTrace[];
}

export const API_URL =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") || "http://127.0.0.1:8000";

export async function apiRequest<T>(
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
  const resp = await fetch(`${API_URL}${path}`, {
    ...options,
    headers,
    cache: "no-store",
  });
  const text = await resp.text();
  const data = text ? JSON.parse(text) : {};
  if (!resp.ok) {
    const detail = data?.detail;
    const message =
      typeof detail === "string"
        ? detail
        : detail?.message || `Request failed (${resp.status})`;
    throw new Error(message);
  }
  return data as T;
}
