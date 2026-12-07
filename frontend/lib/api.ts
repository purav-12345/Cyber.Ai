"use client";

import axios, { type AxiosInstance } from "axios";
import { authHeaders, useAuth } from "@/lib/auth";
import { useMemo } from "react";

import { API_BASE_URL } from "@/lib/config";

/**
 * Axios client for the Cyber.AI API that sends the signed-in user's Clerk
 * session token as `Authorization: Bearer <token>` on every request (in demo mode,
 * the browser's demo session as `X-Demo-Session`).
 */
export function useApi(): AxiosInstance {
  const { getToken } = useAuth();

  return useMemo(() => {
    const client = axios.create({ baseURL: API_BASE_URL });
    client.interceptors.request.use(async (config) => {
      const token = await getToken();
      for (const [name, value] of Object.entries(authHeaders(token))) {
        config.headers.set(name, value);
      }
      return config;
    });
    return client;
  }, [getToken]);
}
