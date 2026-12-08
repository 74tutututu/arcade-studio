// Re-export everything from AuthContext.tsx so callers can import from either path.
export { AuthProvider, useAuth } from './AuthContext';
export type { AuthUser, AuthState } from './AuthContext';
