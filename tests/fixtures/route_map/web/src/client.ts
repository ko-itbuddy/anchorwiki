import axios from "axios";

export const orders = axios.create({ baseURL: "/shop" });
const catalog = axios.create({ baseURL: CATALOG_URL });
export default catalog;
