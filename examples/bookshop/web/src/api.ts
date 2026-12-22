import axios from "axios";

const api = axios.create({ baseURL: "/api" });

export function loadBook(id: string) {
  return api.get(`/books/${id}`);
}

export function placeOrder(bookId: string) {
  return api.post("/orders", { bookId });
}
