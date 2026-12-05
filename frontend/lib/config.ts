/**
 * Base URL of the Cyber.AI FastAPI backend.
 *
 * Set NEXT_PUBLIC_API_BASE_URL at build time (e.g. in Vercel or docker-compose).
 * Defaults to the local development server.
 */
export const API_BASE_URL: string = (
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000"
).replace(/\/+$/, "");
