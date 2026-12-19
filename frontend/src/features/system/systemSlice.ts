import { createAsyncThunk, createSlice } from "@reduxjs/toolkit";

export interface HealthData {
  status: string;
  app: string;
  version: string;
  environment: string;
  timestamp: string;
}

interface SystemState {
  health: HealthData | null;
  loading: boolean;
  error: string | null;
}

const initialState: SystemState = {
  health: null,
  loading: false,
  error: null,
};

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, "") || "http://localhost:8000";

export const fetchBackendHealth = createAsyncThunk<HealthData>(
  "system/fetchBackendHealth",
  async (_, { rejectWithValue }) => {
    try {
      const response = await fetch(`${API_BASE_URL}/api/v1/health`);
      if (!response.ok) {
        return rejectWithValue(`Backend returned HTTP ${response.status}`);
      }
      return (await response.json()) as HealthData;
    } catch (error) {
      return rejectWithValue(
        error instanceof Error ? error.message : "Unable to reach backend API"
      );
    }
  }
);

const systemSlice = createSlice({
  name: "system",
  initialState,
  reducers: {},
  extraReducers: (builder) => {
    builder
      .addCase(fetchBackendHealth.pending, (state) => {
        state.loading = true;
        state.error = null;
      })
      .addCase(fetchBackendHealth.fulfilled, (state, action) => {
        state.loading = false;
        state.health = action.payload;
      })
      .addCase(fetchBackendHealth.rejected, (state, action) => {
        state.loading = false;
        state.health = null;
        state.error =
          typeof action.payload === "string"
            ? action.payload
            : action.error.message || "Health check failed";
      });
  },
});

export default systemSlice.reducer;
