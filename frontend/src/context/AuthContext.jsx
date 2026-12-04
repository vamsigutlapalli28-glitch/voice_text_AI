import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import {
  fetchCurrentUser,
  getStoredToken,
  loginAccount,
  logoutAccount,
  registerAccount,
  setStoredToken,
  updateUserSettings,
} from '../services/api.js';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [token, setToken] = useState(() => getStoredToken());
  const [loading, setLoading] = useState(() => Boolean(getStoredToken()));
  const verifiedTokenRef = useRef('');

  useEffect(() => {
    const theme = user?.theme_preference || 'dark-navy';
    document.documentElement.setAttribute('data-theme', theme);
  }, [user]);

  useEffect(() => {
    if (!token) {
      verifiedTokenRef.current = '';
      setLoading(false);
      return undefined;
    }
    if (verifiedTokenRef.current === token) {
      setLoading(false);
      return undefined;
    }

    let active = true;
    setLoading(true);
    fetchCurrentUser()
      .then((profile) => {
        if (active) {
          verifiedTokenRef.current = token;
          setUser(profile);
        }
      })
      .catch(() => {
        if (active) {
          verifiedTokenRef.current = '';
          setStoredToken('');
          setToken('');
          setUser(null);
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });

    return () => {
      active = false;
    };
  }, [token]);

  useEffect(() => {
    const handleUnauthorized = () => {
      verifiedTokenRef.current = '';
      setStoredToken('');
      setToken('');
      setUser(null);
      setLoading(false);
    };
    window.addEventListener('voicetext:unauthorized', handleUnauthorized);
    return () => window.removeEventListener('voicetext:unauthorized', handleUnauthorized);
  }, []);

  const login = useCallback(async (credentials) => {
    const data = await loginAccount(credentials);
    verifiedTokenRef.current = data.access_token;
    setStoredToken(data.access_token);
    setToken(data.access_token);
    setUser(data.user);
    return data.user;
  }, []);

  const register = useCallback(async (payload) => {
    const data = await registerAccount(payload);
    verifiedTokenRef.current = data.access_token;
    setStoredToken(data.access_token);
    setToken(data.access_token);
    setUser(data.user);
    return data.user;
  }, []);

  const logout = useCallback(async () => {
    try {
      if (getStoredToken()) {
        await logoutAccount();
      }
    } catch {
      // Clear local session even if token already expired
    } finally {
      verifiedTokenRef.current = '';
      setStoredToken('');
      setToken('');
      setUser(null);
    }
  }, []);

  const updateProfile = useCallback(async (payload) => {
    const updated = await updateUserSettings(payload);
    setUser(updated);
    return updated;
  }, []);

  const value = useMemo(
    () => ({
      user,
      token,
      isAuthenticated: Boolean(user && token),
      loading,
      login,
      register,
      logout,
      updateProfile,
    }),
    [user, token, loading, login, register, logout, updateProfile]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used inside an AuthProvider.');
  }
  return ctx;
}
