"use client";

import { createContext, useCallback, useContext, useEffect, useState } from "react";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type AuthUser = {
  id: string;
  email: string;
  full_name: string;
  role: "candidate" | "admin";
  is_active: boolean;
  is_verified: boolean;
};

type TokenResponse = { access_token: string; user: AuthUser };
type AuthContextValue = {
  user: AuthUser | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (fullName: string, email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  authenticatedFetch: (path: string, init?: RequestInit) => Promise<Response>;
  uploadResume: (file: File, onProgress: (percentage: number) => void) => Promise<unknown>;
};

const AuthContext = createContext<AuthContextValue | null>(null);
let refreshInFlight: Promise<TokenResponse | null> | null = null;

async function readError(response: Response): Promise<Error> {
  const body = await response.json().catch(() => null) as { detail?: unknown } | null;
  const detail = typeof body?.detail === "string" ? body.detail : "Request failed. Please try again.";
  return new Error(detail);
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [accessToken, setAccessToken] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const refreshSession = useCallback(async (): Promise<TokenResponse | null> => {
    if (!refreshInFlight) {
      refreshInFlight = fetch(`${API}/api/v1/auth/refresh`, {
        method: "POST",
        credentials: "include",
      }).then(async (response) => {
        if (!response.ok) return null;
        return await response.json() as TokenResponse;
      }).finally(() => { refreshInFlight = null; });
    }
    const result = await refreshInFlight;
    if (result) {
      setAccessToken(result.access_token);
      setUser(result.user);
    }
    return result;
  }, []);

  useEffect(() => {
    let active = true;
    refreshSession().catch(() => null).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [refreshSession]);

  async function login(email: string, password: string) {
    const response = await fetch(`${API}/api/v1/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      body: JSON.stringify({ email, password }),
    });
    if (!response.ok) throw await readError(response);
    const result = await response.json() as TokenResponse;
    setAccessToken(result.access_token);
    setUser(result.user);
  }

  async function register(fullName: string, email: string, password: string) {
    const response = await fetch(`${API}/api/v1/auth/register`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      body: JSON.stringify({ full_name: fullName, email, password }),
    });
    if (!response.ok) throw await readError(response);
    const result = await response.json() as TokenResponse;
    setAccessToken(result.access_token);
    setUser(result.user);
  }

  async function logout() {
    try {
      await fetch(`${API}/api/v1/auth/logout`, { method: "POST", credentials: "include" });
    } catch {
      // Local access state is cleared even when the server cannot be reached.
    } finally {
      setAccessToken(null);
      setUser(null);
    }
  }

  const authenticatedFetch = useCallback(async (path: string, init: RequestInit = {}) => {
    const send = (token: string | null) => fetch(path.startsWith("http") ? path : `${API}${path}`, {
      ...init,
      credentials: "include",
      headers: { ...Object.fromEntries(new Headers(init.headers).entries()), ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    });
    let response = await send(accessToken);
    if (response.status === 401) {
      const refreshed = await refreshSession();
      if (refreshed) response = await send(refreshed.access_token);
      else { setAccessToken(null); setUser(null); }
    }
    return response;
  }, [accessToken, refreshSession]);

  async function uploadResume(file: File, onProgress: (percentage: number) => void) {
    const send = (token: string | null) => new Promise<{ status: number; body: { detail?: string } & Record<string, unknown> }>((resolve, reject) => {
      const request = new XMLHttpRequest();
      request.open("POST", `${API}/api/v1/resumes`);
      request.withCredentials = true;
      if (token) request.setRequestHeader("Authorization", `Bearer ${token}`);
      request.upload.onprogress = (event) => {
        if (event.lengthComputable) onProgress(Math.round((event.loaded / event.total) * 100));
      };
      request.onerror = () => reject(new Error("The resume upload could not reach the server."));
      request.onload = () => {
        let body: { detail?: string } & Record<string, unknown> = {};
        try { body = JSON.parse(request.responseText) as typeof body; } catch { /* Keep the safe fallback. */ }
        resolve({ status: request.status, body });
      };
      const form = new FormData();
      form.append("file", file);
      request.send(form);
    });
    let result = await send(accessToken);
    if (result.status === 401) {
      const refreshed = await refreshSession();
      if (refreshed) result = await send(refreshed.access_token);
      else { setAccessToken(null); setUser(null); }
    }
    if (result.status < 200 || result.status >= 300) {
      throw new Error(result.body.detail ?? "The resume upload failed.");
    }
    onProgress(100);
    return result.body;
  }

  const value: AuthContextValue = { user, loading, login, register, logout, authenticatedFetch, uploadResume };
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider");
  return context;
}
