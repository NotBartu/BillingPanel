import type { ReactNode } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from './AuthContext';

interface NavItem {
  to: string;
  label: string;
  end: boolean;
  icon: ReactNode;
}

const iconProps = {
  width: 18,
  height: 18,
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.8,
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
  'aria-hidden': true,
};

const dashboardIcon = (
  <svg {...iconProps}>
    <rect x="3" y="3" width="7" height="7" rx="1.5" />
    <rect x="14" y="3" width="7" height="7" rx="1.5" />
    <rect x="3" y="14" width="7" height="7" rx="1.5" />
    <rect x="14" y="14" width="7" height="7" rx="1.5" />
  </svg>
);

const serverIcon = (
  <svg {...iconProps}>
    <rect x="3" y="4" width="18" height="7" rx="2" />
    <rect x="3" y="13" width="18" height="7" rx="2" />
    <line x1="7" y1="7.5" x2="7.01" y2="7.5" />
    <line x1="7" y1="16.5" x2="7.01" y2="16.5" />
    <line x1="11" y1="7.5" x2="17" y2="7.5" />
    <line x1="11" y1="16.5" x2="17" y2="16.5" />
  </svg>
);

const walletIcon = (
  <svg {...iconProps}>
    <path d="M3 7.5A2.5 2.5 0 0 1 5.5 5H18a2 2 0 0 1 2 2v1" />
    <rect x="3" y="7.5" width="18" height="12" rx="2.5" />
    <path d="M16 13.5h2.5" />
  </svg>
);

const listIcon = (
  <svg {...iconProps}>
    <line x1="8" y1="6" x2="21" y2="6" />
    <line x1="8" y1="12" x2="21" y2="12" />
    <line x1="8" y1="18" x2="21" y2="18" />
    <line x1="3.5" y1="6" x2="3.51" y2="6" />
    <line x1="3.5" y1="12" x2="3.51" y2="12" />
    <line x1="3.5" y1="18" x2="3.51" y2="18" />
  </svg>
);

const logoutIcon = (
  <svg {...iconProps}>
    <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
    <polyline points="16 17 21 12 16 7" />
    <line x1="21" y1="12" x2="9" y2="12" />
  </svg>
);

const navItems: NavItem[] = [
  { to: '/', label: 'Дашборд', end: true, icon: dashboardIcon },
  { to: '/servers', label: 'Серверы', end: false, icon: serverIcon },
  { to: '/accounts', label: 'Аккаунты', end: false, icon: walletIcon },
  { to: '/transactions', label: 'Транзакции', end: false, icon: listIcon },
];

export default function Layout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  const pageTitle =
    navItems.find((item) =>
      item.end ? location.pathname === item.to : location.pathname.startsWith(item.to),
    )?.label ?? 'BillingPanel';

  const handleLogout = async () => {
    await logout().catch(() => undefined);
    navigate('/login', { replace: true });
  };

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark">₽</span>
          <div className="brand-text">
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
              title={item.label}
              className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}
            >
              <span className="nav-icon">{item.icon}</span>
              <span className="nav-label">{item.label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div className="user-info">
            <span className="user-avatar" aria-hidden="true">
              {(user?.username ?? '?').slice(0, 1).toUpperCase()}
            </span>
            <span className="user-name">{user?.username}</span>
          </div>
          <button
            type="button"
            className="btn btn-ghost btn-sm sidebar-logout"
            onClick={handleLogout}
            title="Выйти"
          >
            {logoutIcon}
            <span className="nav-label">Выйти</span>
          </button>
        </div>
      </aside>

      <div className="main-column">
        <header className="topbar">
          <h1 className="topbar-title">{pageTitle}</h1>
        </header>
        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
