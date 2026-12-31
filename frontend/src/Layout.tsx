import { NavLink, Outlet, useNavigate } from 'react-router-dom';
import { useAuth } from './AuthContext';

const navItems = [
  { to: '/', label: 'Дашборд', end: true },
  { to: '/servers', label: 'Серверы', end: false },
  { to: '/accounts', label: 'Аккаунты', end: false },
  { to: '/transactions', label: 'Транзакции', end: false },
];

export default function Layout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  const handleLogout = async () => {
    await logout().catch(() => undefined);
    navigate('/login', { replace: true });
  };

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark">₽</span>
          <div>
            <div className="brand-name">BillingPanel</div>
            <div className="brand-sub">учёт платежей</div>
          </div>
        </div>
        <nav className="nav">
          {navItems.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
      </aside>

      <div className="main-column">
        <header className="topbar">
          <div className="topbar-user">
            <span className="user-dot" aria-hidden="true" />
            <span>{user?.username}</span>
          </div>
          <button type="button" className="btn btn-ghost" onClick={handleLogout}>
            Выйти
          </button>
        </header>
        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
