import { orders } from "./client";

// orders.get("/commented/out")
/* fetch("/also/commented") */
export const help = "call fetch('/in/a/string') or axios.get('/in/a/string')";

export function load(id: string, url: string, kind: string) {
  orders.get("/orders");
  orders.get<Order[]>(`/orders/${id}`);
  orders.post("orders", { id });
  orders.delete(`/orders/${encodeURIComponent(id)}?force=${kind}`);
  orders.put(`/orders/order-${id}`);
  orders.get(ENDPOINTS.list);
  orders.get(url);
  fetch(`${OTHER_URL}/orders`);
  fetch("/shop/orders/search", { method: "POST" });
  fetch("/shop/orders/search", options);
  fetch("/health");
  fetch("/shop/nowhere");
  fetch("/shop/orders", { method: "PATCH" });
}
