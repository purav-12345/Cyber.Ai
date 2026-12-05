"use client";

import axios, { type AxiosInstance } from "axios";
import { useAuth } from "@clerk/nextjs";
import { useMemo } from "react";

import { API_BASE_URL } from "@/lib/config";

/**
 * Axios client for the Cyber.AI API that sends the signed-in user's Clerk
 * session token as `Authorization: Bearer <token>` on every request.
 */
export function useApi(): AxiosInstance {
  const { getToken } = useAuth();

  return useMemo(() => {
    const client = axios.create({ baseURL: API_BASE_URL });
    client.interceptors.request.use(async (config) => {
      const token = await getToken();
      if (token) {
        config.headers.set("Authorization", `Bearer ${token}`);
      }
      return config;
    });
    return client;
  }, [getToken]);
}
