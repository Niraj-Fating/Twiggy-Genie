export type DietType = "jain" | "veg" | "eggetarian" | "nonveg";

export interface UserProfile {
  id: string;
  email: string;
  name: string;
  diet: DietType;
  allergens: string[];
  city: string;
  lat: number;
  lng: number;
  budget: number | null;
  is_eval: boolean;
  created_at: string;
  updated_at: string;
}

export interface CartRestaurant {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  description: string;
  lat: number;
  lng: number;
  is_open: boolean;
  open_hours: string;
  rating: number;
  price_band: number;
}

export interface CartItem {
  dish_id: string;
  dish_name: string;
  quantity: number;
  price: number;
  line_total: number;
  veg_type: "veg" | "egg" | "nonveg";
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  prep_minutes: number;
}

export interface CartSnapshot {
  restaurant: CartRestaurant | null;
  items: CartItem[];
  item_count: number;
  subtotal: number;
  delivery_eta: number | null;
  high_value_threshold: number;
  requires_high_value_ack: boolean;
  cart_hash: string | null;
}

export type OrderStatus =
  | "PLACED"
  | "ACCEPTED"
  | "PREPARING"
  | "OUT_FOR_DELIVERY"
  | "DELIVERED"
  | "CANCELLED";

export interface OrderItem {
  dish_id: string;
  dish_name: string;
  quantity: number;
  price: number;
  line_total: number;
  veg_type: string;
  jain_friendly: boolean;
  allergens: string[];
}

export interface OrderRecord {
  id: string;
  user_id: string;
  restaurant_id: string;
  confirmation_id: string;
  items: OrderItem[];
  subtotal: number;
  delivery_eta: number;
  status: OrderStatus;
  high_value_confirmed: boolean;
  placed_at: string;
  cancelled_at: string | null;
  elapsed_seconds: number;
  can_cancel: boolean;
}

export interface ToolCallTrace {
  id: string;
  name: string;
  args: Record<string, unknown>;
  status: "running" | "ok" | "error";
  source: "mcp" | "rest";
  result?: unknown;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  toolCalls?: ToolCallTrace[];
  error?: string;
  streaming?: boolean;
  timestamp: string;
}

export interface WeatherInfo {
  temperatureC: number;
  precipitationMm: number;
  weatherCode: number;
  condition: string;
  emoji: string;
  source: "open-meteo" | "fallback";
}

export interface QuickChip {
  id: string;
  label: string;
  prompt: string;
  tag: string;
}
