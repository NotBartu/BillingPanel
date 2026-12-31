import { useEffect, useState } from 'react';
import { errorMessage, get } from '../api';
import { fmtDate, fmtMoney, fmtRelativeDay, kindLabel } from '../format';
import type { Dashboard } from '../types';

export default function DashboardPage() {
  const [data, setData] = useState<Dashboard | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    get<Dashboard>('/dashboard')
      .then((result) => {
        if (!cancelled) {
          setData(result);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(errorMessage(err));
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>Дашборд</h1>
          <p className="page-subtitle">
            {data
              ? `${data.month_label} · аккаунтов: ${data.accounts_count} · серверов: ${data.servers_count}`
              : 'Сводка за текущий месяц'}
          </p>
        </div>
      </div>

      {error && <div className="alert alert-error">{error}</div>}

      {loading && !data && (
        <div className="card empty-state">
          <div className="spinner" aria-label="Загрузка" />
        </div>
      )}

      {data && (
        <>
          <div className="stats-row">
            <div className="card stat-card">
              <div className="stat-label">Пополнено за месяц</div>
              <div className="stat-value amount-topup">{fmtMoney(data.month_topups, 'RUB')}</div>
              <div className="stat-month">{data.month_label}</div>
            </div>
            <div className="card stat-card">
              <div className="stat-label">Списано за месяц</div>
              <div className="stat-value amount-charge">{fmtMoney(data.month_charges, 'RUB')}</div>
              <div className="stat-month">{data.month_label}</div>
            </div>
            <div className="card stat-card">
              <div className="stat-label">Баланс месяца</div>
              <div
                className={`stat-value ${
                  data.month_net > 0 ? 'amount-topup' : data.month_net < 0 ? 'amount-charge' : ''
                }`}
              >
                {fmtMoney(data.month_net, 'RUB')}
              </div>
              <div className="stat-month">{data.month_label}</div>
            </div>
          </div>

          <section className="section">
            <div className="section-head">
              <h2>Аккаунты</h2>
            </div>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Название</th>
                    <th>Провайдер</th>
                    <th className="align-right">Последний баланс</th>
                  </tr>
                </thead>
                <tbody>
                  {data.accounts.length === 0 ? (
                    <tr>
                      <td colSpan={3} className="empty-cell">
                        Аккаунтов пока нет
                      </td>
                    </tr>
                  ) : (
                    data.accounts.map((account) => (
                      <tr key={account.id}>
                        <td>
                          <div className="name-cell">
                            <span className="strong">{account.name}</span>
                            {account.archived && <span className="badge badge-archived">архив</span>}
                          </div>
                        </td>
                        <td className="muted">{account.provider_name}</td>
                        <td className="align-right">
                          {account.last_balance === null ? (
                            <span className="muted">—</span>
                          ) : (
                            <>
                              <div className="strong">
                                {fmtMoney(account.last_balance, account.currency)}
                              </div>
                              {account.last_balance_at && (
                                <div className="cell-sub">
                                  {fmtRelativeDay(account.last_balance_at)}
                                </div>
                              )}
                            </>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>

          <section className="section">
            <div className="section-head">
              <h2>Последние транзакции</h2>
            </div>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Дата</th>
                    <th>Аккаунт</th>
                    <th>Описание</th>
                    <th className="align-right">Сумма</th>
                  </tr>
                </thead>
                <tbody>
                  {data.recent_transactions.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="empty-cell">
                        Транзакций пока нет
                      </td>
                    </tr>
                  ) : (
                    data.recent_transactions.map((tx) => (
                      <tr key={tx.id}>
                        <td className="nowrap muted">{fmtDate(tx.happened_at)}</td>
                        <td>{tx.account_name}</td>
                        <td>
                          <span className={`badge badge-${tx.kind}`}>{kindLabel(tx.kind)}</span>
                          {tx.server_name && <span className="cell-sub-inline">{tx.server_name}</span>}
                        </td>
                        <td
                          className={`align-right strong nowrap ${
                            tx.kind === 'topup' ? 'amount-topup' : 'amount-charge'
                          }`}
                        >
                          {tx.kind === 'topup' ? '+' : '−'}
                          {fmtMoney(Math.abs(tx.amount), tx.currency)}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
