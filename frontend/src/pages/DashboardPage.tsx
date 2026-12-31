import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { errorMessage, get } from '../api';
import {
  chargeHint,
  chargeToneClass,
  daysLeftToneClass,
  fmtCompactMoney,
  fmtDate,
  fmtMoney,
  fmtMonthLabel,
  fmtShortDate,
  kindLabel,
  sourceLabel,
} from '../format';
import type { Account, DailyPoint, DailyResponse, Dashboard, Server } from '../types';

function SourceBadge({ source }: { source: string }) {
  const variant =
    source === 'api' ? 'badge-blue' : source === 'email' ? 'badge-amber' : 'badge-gray';
  return <span className={`badge ${variant}`}>{sourceLabel(source)}</span>;
}

function DayBarChart({ days }: { days: DailyPoint[] }) {
  const hasData = days.some((day) => day.charges > 0 || day.topups > 0);

  if (days.length === 0 || !hasData) {
    return (
      <div className="empty-state compact">
        Пока нет данных за период — добавьте транзакции, и график появится здесь.
      </div>
    );
  }

  const width = 720;
  const height = 200;
  const padLeft = 52;
  const padRight = 8;
  const padTop = 14;
  const padBottom = 26;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  const maxValue = Math.max(
    ...days.map((day) => Math.max(day.charges, day.topups)),
    1,
  );
  const niceMax = (() => {
    const exponent = Math.pow(10, Math.floor(Math.log10(maxValue)));
    const fraction = maxValue / exponent;
    const niceFraction = fraction <= 1 ? 1 : fraction <= 2 ? 2 : fraction <= 5 ? 5 : 10;
    return niceFraction * exponent;
  })();

  const groupW = plotW / days.length;
  const barW = Math.max(2, Math.min(8, groupW * 0.3));
  const gap = Math.max(1, barW * 0.18);

  const ticks = [0, 0.25, 0.5, 0.75, 1];

  return (
    <div className="chart-wrap">
      <div className="chart-legend">
        <span className="legend-item">
          <span className="legend-dot legend-charge" /> Списания
        </span>
        <span className="legend-item">
          <span className="legend-dot legend-topup" /> Пополнения
        </span>
      </div>
      <svg
        className="chart-svg"
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label="Расходы и пополнения за 30 дней"
      >
        {ticks.map((tick) => {
          const y = padTop + plotH - plotH * tick;
          return (
            <g key={tick}>
              <line
                x1={padLeft}
                x2={width - padRight}
                y1={y}
                y2={y}
                stroke="rgba(255,255,255,0.06)"
                strokeDasharray={tick === 0 ? undefined : '3 4'}
              />
              <text
                x={padLeft - 8}
                y={y + 4}
                textAnchor="end"
                className="chart-axis-text"
              >
                {fmtCompactMoney(niceMax * tick)}
              </text>
            </g>
          );
        })}

        {days.map((day, index) => {
          const groupX = padLeft + index * groupW;
          const chargesH = (day.charges / niceMax) * plotH;
          const topupsH = (day.topups / niceMax) * plotH;
          const chargesX = groupX + groupW / 2 - barW - gap / 2;
          const topupsX = groupX + groupW / 2 + gap / 2;
          const showLabel = index % 5 === 0 || index === days.length - 1;
          return (
            <g key={day.date}>
              {day.charges > 0 && (
                <rect
                  x={chargesX}
                  y={padTop + plotH - chargesH}
                  width={barW}
                  height={chargesH}
                  rx={Math.min(2, chargesH / 2)}
                  fill="#4f8cff"
                >
                  <title>{`${day.date}: списано ${fmtMoney(day.charges, 'RUB')}`}</title>
                </rect>
              )}
              {day.topups > 0 && (
                <rect
                  x={topupsX}
                  y={padTop + plotH - topupsH}
                  width={barW}
                  height={topupsH}
                  rx={Math.min(2, topupsH / 2)}
                  fill="#34c98e"
                  opacity={0.85}
                >
                  <title>{`${day.date}: пополнено ${fmtMoney(day.topups, 'RUB')}`}</title>
                </rect>
              )}
              {showLabel && (
                <text
                  x={groupX + groupW / 2}
                  y={height - 8}
                  textAnchor="middle"
                  className="chart-axis-text"
                >
                  {fmtShortDate(day.date)}
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

export default function DashboardPage() {
  const [data, setData] = useState<Dashboard | null>(null);
  const [daily, setDaily] = useState<DailyPoint[]>([]);
  const [servers, setServers] = useState<Server[]>([]);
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
    get<DailyResponse>('/dashboard/daily?days=30')
      .then((result) => {
        if (!cancelled) {
          setDaily(result.days);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setDaily([]);
        }
      });
    get<Server[]>('/servers')
      .then((result) => {
        if (!cancelled) {
          setServers(result);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setServers([]);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const upcomingCharges = useMemo(() => {
    return servers
      .filter((server) => !server.archived && server.next_charge_at)
      .sort(
        (a, b) =>
          new Date(a.next_charge_at as string).getTime() -
          new Date(b.next_charge_at as string).getTime(),
      )
      .slice(0, 6);
  }, [servers]);

  const nearestCharge = upcomingCharges[0] ?? null;

  const accountsById = useMemo(() => {
    const map = new Map<number, Account>();
    for (const account of data?.accounts ?? []) {
      map.set(account.id, account);
    }
    return map;
  }, [data]);

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>Дашборд</h1>
          <p className="page-subtitle">
            {data
              ? `${fmtMonthLabel(data.month_label)} · аккаунтов: ${data.accounts_count} · серверов: ${data.servers_count}`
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
          <div className="kpi-grid">
            <div className="card kpi-card kpi-card-charge">
              <div className="kpi-label">Списано за месяц</div>
              <div className="kpi-value tone-danger">
                {fmtMoney(data.month_charges, 'RUB')}
              </div>
              <div className="kpi-sub">{fmtMonthLabel(data.month_label)}</div>
            </div>
            <div className="card kpi-card kpi-card-topup">
              <div className="kpi-label">Пополнено за месяц</div>
              <div className="kpi-value tone-success">
                {fmtMoney(data.month_topups, 'RUB')}
              </div>
              <div className="kpi-sub">{fmtMonthLabel(data.month_label)}</div>
            </div>
            <div className="card kpi-card">
              <div className="kpi-label">Итог месяца</div>
              <div
                className={`kpi-value ${
                  data.month_net > 0
                    ? 'tone-success'
                    : data.month_net < 0
                      ? 'tone-danger'
                      : ''
                }`}
              >
                {data.month_net > 0 ? '+' : ''}
                {fmtMoney(data.month_net, 'RUB')}
              </div>
              <div className="kpi-sub">пополнения минус списания</div>
            </div>
            <div className="card kpi-card">
              <div className="kpi-label">Ближайшее списание</div>
              {nearestCharge?.next_charge_at ? (
                <>
                  <div className="kpi-value kpi-value-date">
                    {fmtDate(nearestCharge.next_charge_at)}
                  </div>
                  <div className={`kpi-sub ${chargeToneClass(nearestCharge.next_charge_at)}`}>
                    {chargeHint(nearestCharge.next_charge_at)} · {nearestCharge.name}
                  </div>
                </>
              ) : (
                <>
                  <div className="kpi-value kpi-value-date muted">нет дат</div>
                  <div className="kpi-sub">укажите дату списания у сервера</div>
                </>
              )}
            </div>
          </div>

          <section className="section">
            <div className="card chart-card">
              <div className="section-head">
                <h2>Расходы за 30 дней</h2>
                <span className="section-meta">в рублях</span>
              </div>
              <DayBarChart days={daily} />
            </div>
          </section>

          <section className="section">
            <div className="section-head">
              <h2>Аккаунты</h2>
              <Link to="/accounts" className="link-more">
                Все аккаунты →
              </Link>
            </div>
            {data.accounts.length === 0 ? (
              <div className="card empty-state">
                <div className="empty-title">Аккаунтов пока нет</div>
                <div className="empty-hint">
                  Пока пусто — добавьте аккаунт на странице «Аккаунты»
                </div>
              </div>
            ) : (
              <div className="card-grid">
                {data.accounts.map((account) => {
                  const forecast = account.forecast;
                  const balance = forecast?.balance ?? account.last_balance;
                  const currency = forecast?.currency ?? account.currency;
                  const daysLeft = forecast?.days_left ?? null;
                  const hasForecast =
                    forecast !== null &&
                    (forecast.avg_daily_charge !== null || forecast.days_left !== null);
                  const progressWidth =
                    daysLeft === null ? 0 : Math.min(Math.max(daysLeft, 0) / 30, 1) * 100;
                  const tone = daysLeft === null ? 'tone-muted' : daysLeftToneClass(daysLeft);
                  return (
                    <div
                      key={account.id}
                      className={`card account-card${account.archived ? ' is-archived' : ''}`}
                    >
                      <div className="account-card-head">
                        <span className="badge badge-blue">{account.provider_name}</span>
                        {account.archived && <span className="badge badge-gray">архив</span>}
                      </div>
                      <div className="account-card-name">{account.name}</div>
                      <div className="account-card-balance">
                        {balance === null ? '—' : fmtMoney(balance, currency)}
                      </div>
                      {hasForecast ? (
                        <>
                          {forecast?.avg_daily_charge !== null &&
                            forecast?.avg_daily_charge !== undefined && (
                              <div className="account-card-daily">
                                ≈ {fmtMoney(forecast.avg_daily_charge, currency)}/день
                              </div>
                            )}
                          {daysLeft !== null ? (
                            <>
                              <div className="progress">
                                <div
                                  className={`progress-bar ${tone}`}
                                  style={{ width: `${progressWidth}%` }}
                                />
                              </div>
                              <div className={`account-card-days ${tone}`}>
                                хватит на{' '}
                                {daysLeft.toLocaleString('ru-RU', {
                                  maximumFractionDigits: 1,
                                })}{' '}
                                дн.
                              </div>
                              {forecast?.depletion_date && (
                                <div className="account-card-meta">
                                  до {fmtDate(forecast.depletion_date)}
                                </div>
                              )}
                            </>
                          ) : (
                            <div className="account-card-meta">прогноз недоступен</div>
                          )}
                          {forecast?.recommended_topup_30d !== null &&
                            forecast?.recommended_topup_30d !== undefined &&
                            forecast.recommended_topup_30d > 0 && (
                              <div className="account-card-topup">
                                пополнить ≈{' '}
                                {fmtMoney(forecast.recommended_topup_30d, currency)}
                              </div>
                            )}
                        </>
                      ) : (
                        <div className="account-card-meta">прогноз недоступен</div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          <div className="dashboard-columns">
            <section className="section">
              <div className="section-head">
                <h2>Ближайшие списания</h2>
                <Link to="/servers" className="link-more">
                  Все серверы →
                </Link>
              </div>
              <div className="card list-card">
                {upcomingCharges.length === 0 ? (
                  <div className="empty-state compact">
                    <div className="empty-title">Дат списаний нет</div>
                    <div className="empty-hint">
                      Добавьте дату списания на странице «Серверы»
                    </div>
                  </div>
                ) : (
                  <ul className="upcoming-list">
                    {upcomingCharges.map((server) => {
                      const account = accountsById.get(server.account_id);
                      const hintTone = server.next_charge_at
                        ? chargeToneClass(server.next_charge_at)
                        : 'tone-muted';
                      return (
                        <li key={server.id} className="upcoming-item">
                          <div className="upcoming-main">
                            <div className="upcoming-name">
                              {server.name}
                              <span className="badge badge-gray">
                                {account?.provider_name ?? `Аккаунт #${server.account_id}`}
                              </span>
                            </div>
                            <div className="upcoming-sub">
                              {account?.name ?? '—'}
                              {server.plan ? ` · ${server.plan}` : ''}
                            </div>
                          </div>
                          <div className="upcoming-side">
                            <div className="upcoming-date">
                              {server.next_charge_at ? fmtDate(server.next_charge_at) : '—'}
                            </div>
                            <div className={`upcoming-hint ${hintTone}`}>
                              {server.next_charge_at ? chargeHint(server.next_charge_at) : '—'}
                              {server.price !== null
                                ? ` · ${fmtMoney(server.price, server.currency)}`
                                : ''}
                            </div>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            </section>

            <section className="section">
              <div className="section-head">
                <h2>Последние транзакции</h2>
                <Link to="/transactions" className="link-more">
                  Все транзакции →
                </Link>
              </div>
              <div className="table-wrap">
                <table className="data-table compact">
                  <thead>
                    <tr>
                      <th>Дата</th>
                      <th>Аккаунт</th>
                      <th>Описание</th>
                      <th className="align-right">Сумма</th>
                      <th>Источник</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.recent_transactions.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="empty-cell">
                          Транзакций пока нет
                        </td>
                      </tr>
                    ) : (
                      data.recent_transactions.slice(0, 8).map((tx) => (
                        <tr key={tx.id}>
                          <td className="nowrap muted">{fmtDate(tx.happened_at)}</td>
                          <td>{tx.account_name}</td>
                          <td>
                            <div className="tx-desc">
                              <span className={`badge ${tx.kind === 'topup' ? 'badge-green' : 'badge-red'}`}>
                                {kindLabel(tx.kind)}
                              </span>
                              {tx.server_name ? (
                                <span className="tx-desc-text">{tx.server_name}</span>
                              ) : tx.note ? (
                                <span className="tx-desc-text">{tx.note}</span>
                              ) : null}
                            </div>
                          </td>
                          <td
                            className={`align-right strong nowrap ${
                              tx.kind === 'topup' ? 'amount-topup' : 'amount-charge'
                            }`}
                          >
                            {tx.kind === 'topup' ? '+' : '−'}
                            {fmtMoney(Math.abs(tx.amount), tx.currency)}
                          </td>
                          <td>
                            <SourceBadge source={tx.source} />
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          </div>
        </>
      )}
    </div>
  );
}
