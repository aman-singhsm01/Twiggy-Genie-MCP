export type DietType = "veg" | "jain" | "eggetarian" | "nonveg";

export type OrderStatus =
  | "PLACED"
  | "ACCEPTED"
  | "PREPARING"
  | "OUT_FOR_DELIVERY"
  | "DELIVERED"
  | "CANCELLED";

export interface UserProfile {
  id: string;
  email: string;
  name: string;
  city: string;
  address: string;
  lat: number;
  lng: number;
  diet: DietType;
  allergens: string[];
  default_budget: number;
}

export interface RestaurantSummary {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  description: string;
  lat: number;
  lng: number;
  rating: number;
  open_hours: string;
  is_open: boolean;
  price_band: number;
  distance_km: number;
  travel_minutes: number;
  eta_minutes: number;
}

export interface MenuDish {
  id: string;
  restaurant_id: string;
  name: string;
  veg_type: "veg" | "egg" | "nonveg";
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price: number;
  prep_minutes: number;
  rating: number;
  eta_minutes: number;
  is_safe_for_user: boolean;
  safety_warnings: string[];
}

export interface CartLineItem {
  dish_id: string;
  name: string;
  price: number;
  quantity: number;
  line_total: number;
}

export interface CartState {
  restaurant: RestaurantSummary | null;
  items: CartLineItem[];
  subtotal: number;
  delivery_fee: number;
  total_amount: number;
  eta_minutes: number;
}

export interface OrderState {
  order_id: string;
  user_id?: string;
  restaurant_id: string;
  restaurant_name?: string | null;
  items: CartLineItem[];
  total_amount: number;
  delivery_address: string;
  eta_minutes: number;
  status: OrderStatus;
  is_group_order?: boolean;
  created_at?: string;
  updated_at: string;
}

export interface ToolTraceItem {
  id: string;
  tool: string;
  input: unknown;
  output?: unknown;
  status: "running" | "success" | "error";
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  toolTraces?: ToolTraceItem[];
  isStreaming?: boolean;
  timestamp: string;
}

export interface GroupCartMember {
  user_id: string;
  name: string;
  is_ready: boolean;
}

export interface GroupCartMemberBucket {
  user_id: string;
  name: string;
  subtotal: number;
  items: CartLineItem[];
}

export interface GroupCartState {
  code: string;
  restaurant_id: string;
  restaurant_name: string;
  host_user_id: string;
  members: GroupCartMember[];
  items: (CartLineItem & { user_id: string; user_name: string })[];
  per_member: GroupCartMemberBucket[];
  subtotal: number;
  delivery_fee: number;
  total_amount: number;
  all_ready: boolean;
  status?: "OPEN" | "ORDERED";
  order_id?: string | null;
}

export const SUPPORTED_CITIES = [
  "Bengaluru",
  "Mumbai",
  "Delhi",
  "Hyderabad",
  "Chennai",
  "Pune",
] as const;

export const COMMON_ALLERGENS = [
  "peanut",
  "tree_nut",
  "dairy",
  "gluten",
  "soy",
  "egg",
  "shellfish",
  "sesame",
] as const;

export const ORDER_STEPS: OrderStatus[] = [
  "PLACED",
  "ACCEPTED",
  "PREPARING",
  "OUT_FOR_DELIVERY",
  "DELIVERED",
];