import { createContext } from "react";
import { api as send } from "./market/shared";

export type User = {
  username: string;
  expires: number;
  role: string;
  sensitive: boolean;
};
export const Access = createContext<User>({
  username: "",
  expires: 0,
  role: "viewer",
  sensitive: false,
});

export function api<T>(url: string, body?: object): Promise<T> {
  return send("/api/admin" + url, body);
}

export function labParams() {
  return new URLSearchParams(location.hash.split("?")[1] || location.search);
}
export const labHome = location.pathname.startsWith("/admin") ? "/admin/evaluations" : "#admin/lab";
