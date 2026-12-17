import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { auth, AuthUser, getMeta, getToken, PublicMeta, UNAUTHORIZED_EVENT } from '../services/api';

interface Session {
  /** undefined while the stored session is being checked, null when signed out. */
  user: AuthUser | null | undefined;
  meta: PublicMeta | null;
  signIn: (user: AuthUser) => void;
  signOut: () => void;
}

const SessionContext = createContext<Session | null>(null);

export const SessionProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  // No stored token means signed out right away: the landing page renders without waiting.
  const [user, setUser] = useState<AuthUser | null | undefined>(() => (getToken() ? undefined : null));
  const [meta, setMeta] = useState<PublicMeta | null>(null);

  useEffect(() => {
    getMeta().then(setMeta);
    auth.me().then(setUser).catch(() => setUser(null));
    const onUnauthorized = () => setUser(null);
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, []);

  const signOut = useCallback(() => {
    auth.logout();
    setUser(null);
  }, []);

  const value = useMemo<Session>(() => ({ user, meta, signIn: setUser, signOut }), [user, meta, signOut]);
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
};

export function useSession(): Session {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error('useSession must be used inside SessionProvider');
  return ctx;
}
