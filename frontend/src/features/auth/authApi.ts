import { apiRequest } from "../../services/apiClient";
import type {
  AuthTokenResponse,
  LoginPayload,
  MessageResponse,
  RegisterPayload,
  User,
} from "../../types/auth";

export function registerApi(payload: RegisterPayload): Promise<AuthTokenResponse> {
  return apiRequest<AuthTokenResponse>("/api/v1/auth/register", {
    method: "POST",
    body: JSON.stringify(payload),
    skipAuthRefresh: true,
  });
}

export function loginApi(payload: LoginPayload): Promise<AuthTokenResponse> {
  return apiRequest<AuthTokenResponse>("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify(payload),
    skipAuthRefresh: true,
  });
}

export function refreshApi(): Promise<AuthTokenResponse> {
  return apiRequest<AuthTokenResponse>("/api/v1/auth/refresh", {
    method: "POST",
    skipAuthRefresh: true,
  });
}

export function logoutApi(): Promise<MessageResponse> {
  return apiRequest<MessageResponse>("/api/v1/auth/logout", {
    method: "POST",
    skipAuthRefresh: true,
  });
}

export function getMeApi(): Promise<User> {
  return apiRequest<User>("/api/v1/auth/me", {
    method: "GET",
  });
}
