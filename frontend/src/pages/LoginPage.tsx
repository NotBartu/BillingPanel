import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Navigate, useNavigate } from 'react-router-dom';
import { errorMessage, post } from '../api';
import { useAuth } from '../AuthContext';
import type { User } from '../types';

declare global {
  interface Window {
    Telegram?: {
      WebApp?: {
        initData?: string;
        ready?: () => void;
        expand?: () => void;
      };
    };
  }
}

export default function LoginPage() {
  const { user, loading, login, refresh } = useAuth();
  const navigate = useNavigate();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const initData = window.Telegram?.WebApp?.initData ?? '';
  const [autoTrying, setAutoTrying] = useState(Boolean(initData));
  const autoAttempted = useRef(false);

  useEffect(() => {
    const webApp = window.Telegram?.WebApp;
    try {
      webApp?.ready?.();
      webApp?.expand?.();
    } catch {
      /* ignore */
    }

    if (!initData || autoAttempted.current) {
      return;
    }
    autoAttempted.current = true;

    let cancelled = false;
    (async () => {
      try {
        await post<User>('/auth/telegram', { init_data: initData });
        await refresh();
        if (!cancelled) {
          navigate('/', { replace: true });
        }
      } catch (err) {
        if (!cancelled) {
          setError(errorMessage(err));
          setAutoTrying(false);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [initData, refresh, navigate]);

  if (loading) {
    return (
      <div className="page-loader">
        <div className="spinner" aria-label="Загрузка" />
      </div>
    );
  }

  if (user) {
    return <Navigate to="/" replace />;
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(username.trim(), password);
      navigate('/', { replace: true });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  if (autoTrying) {
    return (
      <div className="login-shell">
        <div className="login-card">
          <div className="login-brand">
            <span className="brand-mark">₽</span>
            <span>BillingPanel</span>
          </div>
          <div className="page-loader">
            <div className="spinner" aria-label="Вход через Telegram" />
          </div>
          <p className="login-sub" style={{ textAlign: 'center' }}>
            Вход через Telegram…
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="login-shell">
      <div className="login-card">
        <div className="login-brand">
          <span className="brand-mark">₽</span>
          <span>BillingPanel</span>
        </div>
        <h1>Вход в панель</h1>
        <p className="login-sub">Учёт платежей за хостинг</p>

        {error && <div className="alert alert-error">{error}</div>}

        <form onSubmit={handleSubmit} className="form-stack">
          <div className="form-field">
            <label htmlFor="login-username">Имя пользователя</label>
            <input
              id="login-username"
              name="username"
              type="text"
              autoComplete="username"
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              required
              autoFocus
            />
          </div>
          <div className="form-field">
            <label htmlFor="login-password">Пароль</label>
            <input
              id="login-password"
              name="password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              required
            />
          </div>
          <button type="submit" className="btn btn-primary btn-block" disabled={submitting}>
            {submitting ? 'Вход…' : 'Войти'}
          </button>
        </form>
      </div>
    </div>
  );
}
