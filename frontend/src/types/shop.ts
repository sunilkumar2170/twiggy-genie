export type Restaurant = {
  id: string;
  name: string;
  cuisine: string;
  rating: number;
  is_open: boolean;
  price: number;
  eta: number;
  city: string;
  open_hours: string;
};
export type Dish = Restaurant & {
  veg_type: string;
  spice_level: number;
  allergens: string[];
  restaurant_id: string;
  restaurant_name: string;
  jain_friendly: boolean;
};
export type Results<T> = {
  items: T[];
  page: number;
  total: number;
  limit: number;
  mode: string;
};
export type Profile = {
  id?: string;
  email: string | null;
  full_name: string;
  address: string;
  city: string;
  lat: number | null;
  lng: number | null;
  diet: string;
  budget: number | null;
  preferred_cuisines: string[];
  allergens: string[];
  spice_preference: number | null;
  provider: string;
};
export type Cart = {
  id: string;
  restaurant_name: string;
  group?: boolean;
  explicit_budget?: number;
  address: string;
  eta: number;
  items: {
    id: string;
    dish_id: string;
    quantity: number;
    name: string;
    price: number;
  }[];
  total: number;
  charges: number;
  high_value: boolean;
  over_budget: boolean;
  budget: number;
  confirmation_id: string;
  expires_at: string;
  status: string;
  created_at: string;
  history?: { status: string; created_at: string }[];
};
