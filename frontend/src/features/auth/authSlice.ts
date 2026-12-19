import { createAsyncThunk, createSlice } from "@reduxjs/toolkit";
import { setAccessToken } from "../../services/apiClient";
import type { LoginPayload, RegisterPayload, User } from "../../types/auth";
import {
  getMeApi,
  loginApi,
  logoutApi,
  refreshApi,
  registerApi,
} from "./authApi";

interface AuthState {
  user: User | null;
  isAuthenticated: boolean;
  initializing: boolean;
  loading: boolean;
  error: string | null;
}

const initialState: AuthState = {
  user: null,
  isAuthenticated: false,
  initializing: true,
  loading: false,
  error: null,
};

function extractErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message) {
    return error.message;
  }
  return fallback;
}

export const initializeAuth = createAsyncThunk<User | null>(
  "auth/initialize",
  async () => {
    try {
      const authData = await refreshApi();
      setAccessToken(authData.access_token);
      return authData.user;
    } catch {
      setAccessToken(null);
      return null;
    }
  }
);

export const registerUser = createAsyncThunk<User, RegisterPayload>(
  "auth/register",
  async (payload, { rejectWithValue }) => {
    try {
      const data = await registerApi(payload);
      setAccessToken(data.access_token);
      return data.user;
    } catch (error) {
      setAccessToken(null);
      return rejectWithValue(extractErrorMessage(error, "Registration failed."));
    }
  }
);

export const loginUser = createAsyncThunk<User, LoginPayload>(
  "auth/login",
  async (payload, { rejectWithValue }) => {
    try {
      const data = await loginApi(payload);
      setAccessToken(data.access_token);
      return data.user;
    } catch (error) {
      setAccessToken(null);
      return rejectWithValue(extractErrorMessage(error, "Invalid credentials."));
    }
  }
);

export const fetchCurrentUser = createAsyncThunk<User>(
  "auth/fetchCurrentUser",
  async (_, { rejectWithValue }) => {
    try {
      return await getMeApi();
    } catch (error) {
      return rejectWithValue(extractErrorMessage(error, "Unable to fetch profile."));
    }
  }
);

export const logoutUser = createAsyncThunk<void>("auth/logout", async () => {
  try {
    await logoutApi();
  } finally {
    setAccessToken(null);
  }
});

const authSlice = createSlice({
  name: "auth",
  initialState,
  reducers: {
    clearAuthError: (state) => {
      state.error = null;
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(initializeAuth.pending, (state) => {
        state.initializing = true;
      })
      .addCase(initializeAuth.fulfilled, (state, action) => {
        state.initializing = false;
        state.user = action.payload;
        state.isAuthenticated = Boolean(action.payload);
      })
      .addCase(initializeAuth.rejected, (state) => {
        state.initializing = false;
        state.user = null;
        state.isAuthenticated = false;
      })
      .addCase(registerUser.pending, (state) => {
        state.loading = true;
        state.error = null;
      })
      .addCase(registerUser.fulfilled, (state, action) => {
        state.loading = false;
        state.user = action.payload;
        state.isAuthenticated = true;
      })
      .addCase(registerUser.rejected, (state, action) => {
        state.loading = false;
        state.user = null;
        state.isAuthenticated = false;
        state.error =
          typeof action.payload === "string"
            ? action.payload
            : "Registration failed.";
      })
      .addCase(loginUser.pending, (state) => {
        state.loading = true;
        state.error = null;
      })
      .addCase(loginUser.fulfilled, (state, action) => {
        state.loading = false;
        state.user = action.payload;
        state.isAuthenticated = true;
      })
      .addCase(loginUser.rejected, (state, action) => {
        state.loading = false;
        state.user = null;
        state.isAuthenticated = false;
        state.error =
          typeof action.payload === "string"
            ? action.payload
            : "Authentication failed.";
      })
      .addCase(fetchCurrentUser.fulfilled, (state, action) => {
        state.user = action.payload;
        state.isAuthenticated = true;
      })
      .addCase(fetchCurrentUser.rejected, (state) => {
        state.user = null;
        state.isAuthenticated = false;
      })
      .addCase(logoutUser.pending, (state) => {
        state.loading = true;
      })
      .addCase(logoutUser.fulfilled, (state) => {
        state.loading = false;
        state.user = null;
        state.isAuthenticated = false;
        state.error = null;
      })
      .addCase(logoutUser.rejected, (state) => {
        state.loading = false;
        state.user = null;
        state.isAuthenticated = false;
      });
  },
});

export const { clearAuthError } = authSlice.actions;
export default authSlice.reducer;
