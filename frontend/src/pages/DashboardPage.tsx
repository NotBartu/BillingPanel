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
                    <th className="align-right">Баланс и прогноз</th>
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
                    data.accounts.map((account) => {
                      const forecast = account.forecast;
                      const balance = forecast?.balance ?? account.last_balance;
                      const currency = forecast?.currency ?? account.currency;
                      const daysLeft = forecast?.days_left;
                      const forecastClass =
                        daysLeft === null || daysLeft === undefined
                          ? ''
                          : daysLeft <= 3
                            ? 'forecast-danger'
                            : daysLeft <= 7
                              ? 'forecast-warn'
                              : 'forecast-ok';
                      return (
                        <tr key={account.id}>
                          <td>
                            <div className="name-cell">
                              <span className="strong">{account.name}</span>
                              {account.archived && (
                                <span className="badge badge-archived">архив</span>
                              )}
                            </div>
                          </td>
                          <td className="muted">{account.provider_name}</td>
                          <td className="align-right">
                            {balance === null ? (
                              <span className="muted">—</span>
                            ) : (
                              <>
                                <div className="strong">
                                  Баланс: {fmtMoney(balance, currency)}
                                </div>
                                {forecast?.avg_daily_charge !== null &&
                                  forecast?.avg_daily_charge !== undefined && (
                                    <div className="cell-sub">
                                      ≈ {fmtMoney(forecast.avg_daily_charge, forecast.currency)}
                                      /день
                                    </div>
                                  )}
                                {daysLeft !== null && daysLeft !== undefined && (
                                  <>
                                    <div className={`cell-sub ${forecastClass}`}>
                                      хватит на{' '}
                                      {daysLeft.toLocaleString('ru-RU', {
                                        maximumFractionDigits: 1,
                                      })}{' '}
                                      дн.
                                    </div>
                                    {forecast?.depletion_date && (
                                      <div className={`cell-sub ${forecastClass}`}>
                                        до {fmtDate(forecast.depletion_date)}
                                      </div>
                                    )}
                                  </>
                                )}
                                {forecast && forecast.days_left === null && (
                                  <div className="cell-sub">прогноз недоступен</div>
                                )}
                                {forecast?.recommended_topup_30d !== null &&
                                  forecast?.recommended_topup_30d !== undefined &&
                                  forecast.recommended_topup_30d > 0 && (
                                    <div className="cell-sub">
                                      рекомендуется пополнить ~
                                      {fmtMoney(
                                        forecast.recommended_topup_30d,
                                        forecast.currency,
                                      )}{' '}
                                      (на 30 дней)
                                    </div>
                                  )}
                                {account.last_balance_at && !forecast && (
                                  <div className="cell-sub">
                                    {fmtRelativeDay(account.last_balance_at)}
                                  </div>
                                )}
                              </>
                            )}
                          </td>
                        </tr>
                      );
                    })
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
