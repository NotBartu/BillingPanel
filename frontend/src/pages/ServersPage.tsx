import { useEffect, useState, type FormEvent } from 'react';
import { del, errorMessage, get, patch, post } from '../api';
import { chargeHint, cycleLabel, fmtDate, fmtMoney } from '../format';
import { Modal } from '../Modal';
import type { Account, Server, ServerCreate, ServerPatch } from '../types';

const cycleOptions = ['balance', 'monthly', 'quarterly', 'semiannual', 'annual', 'once'];

export default function ServersPage() {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [servers, setServers] = useState<Server[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const [accountFilter, setAccountFilter] = useState('');
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<Server | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    const serverPath = accountFilter
      ? `/servers?account_id=${encodeURIComponent(accountFilter)}`
      : '/servers';
    Promise.all([get<Account[]>('/accounts'), get<Server[]>(serverPath)])
      .then(([accountList, serverList]) => {
        if (!cancelled) {
          setAccounts(accountList);
          setServers(serverList);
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
  }, [accountFilter, version]);

  const accountNames = new Map(accounts.map((account) => [account.id, account.name]));

  const handleDelete = async (server: Server) => {
    if (!window.confirm(`Удалить сервер «${server.name}»?`)) {
      return;
    }
    try {
      await del(`/servers/${server.id}`);
      setVersion((value) => value + 1);
    } catch (err) {
      window.alert(errorMessage(err));
    }
  };

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>Серверы</h1>
          <p className="page-subtitle">Серверы и тарифы хостинга</p>
        </div>
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => {
            setEditing(null);
            setCreating(true);
          }}
          disabled={accounts.length === 0}
          title={accounts.length === 0 ? 'Сначала добавьте аккаунт' : undefined}
        >
          Добавить сервер
        </button>
      </div>

      <div className="toolbar">
        <label className="filter-inline" htmlFor="server-account-filter">
          <span>Аккаунт:</span>
          <select
            id="server-account-filter"
            value={accountFilter}
            onChange={(event) => {
              setServers([]);
              setAccountFilter(event.target.value);
            }}
          >
            <option value="">все</option>
            {accounts.map((account) => (
              <option key={account.id} value={account.id}>
                {account.name}
              </option>
            ))}
          </select>
        </label>
      </div>

      {error && <div className="alert alert-error">{error}</div>}

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Аккаунт</th>
              <th>Сервер</th>
              <th>Тариф</th>
              <th className="align-right">Расход 30 дн.</th>
              <th>Списание</th>
              <th>IP</th>
              <th className="align-right">Цена</th>
              <th className="align-right">Скидка</th>
              <th className="align-right">Действия</th>
            </tr>
          </thead>
          <tbody>
            {loading && servers.length === 0 ? (
              <tr>
                <td colSpan={9} className="empty-cell">
                  Загрузка…
                </td>
              </tr>
            ) : servers.length === 0 ? (
              <tr>
                <td colSpan={9} className="empty-cell">
                  Серверов пока нет
                </td>
              </tr>
            ) : (
              servers.map((server) => (
                <tr key={server.id}>
                  <td>{accountNames.get(server.account_id) ?? `Аккаунт #${server.account_id}`}</td>
                  <td>
                    <div className="name-cell">
                      <span className="strong">{server.name}</span>
                      {server.archived && <span className="badge badge-archived">архив</span>}
                    </div>
                    {server.note && <div className="cell-sub note-text">{server.note}</div>}
                  </td>
                  <td>{server.plan}</td>
                  <td className="align-right nowrap">
                    {server.spend_30d === null || server.spend_30d === undefined ? (
                      <span className="muted">—</span>
                    ) : (
                      fmtMoney(server.spend_30d, server.currency)
                    )}
                  </td>
                  <td className="nowrap">
                    {server.next_charge_at ? (
                      <>
                        <div>{fmtDate(server.next_charge_at)}</div>
                        <div className="cell-sub charge-hint">
                          {chargeHint(server.next_charge_at)}
                        </div>
                      </>
                    ) : (
                      <span className="muted">—</span>
                    )}
                  </td>
                  <td className="nowrap">
                    {server.ip ? server.ip : <span className="muted">—</span>}
                  </td>
                  <td className="align-right">
                    {server.price === null ? (
                      <span className="muted">—</span>
                    ) : (
                      <>
                        <div className="strong nowrap">
                          {fmtMoney(server.price, server.currency)}
                        </div>
                        <div className="cell-sub">{cycleLabel(server.cycle)}</div>
                      </>
                    )}
                  </td>
                  <td className="align-right nowrap">
                    {server.discount_pct === null ? (
                      <span className="muted">—</span>
                    ) : (
                      `${server.discount_pct}%`
                    )}
                  </td>
                  <td>
                    <div className="action-group">
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => {
                          setCreating(false);
                          setEditing(server);
                        }}
                      >
                        Изменить
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm btn-danger"
                        onClick={() => void handleDelete(server)}
                      >
                        Удалить
                      </button>
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {(creating || editing) && (
        <ServerModal
          accounts={accounts}
          server={editing}
          defaultAccountId={accountFilter}
          onClose={() => {
            setCreating(false);
            setEditing(null);
          }}
          onSaved={() => {
            setCreating(false);
            setEditing(null);
            setVersion((value) => value + 1);
          }}
        />
      )}
    </div>
  );
}

interface ServerModalProps {
  accounts: Account[];
  server: Server | null;
  defaultAccountId: string;
  onClose: () => void;
  onSaved: () => void;
}

function ServerModal({ accounts, server, defaultAccountId, onClose, onSaved }: ServerModalProps) {
  const isEdit = server !== null;
  const initialAccountId = server
    ? String(server.account_id)
    : defaultAccountId && accounts.some((account) => String(account.id) === defaultAccountId)
      ? defaultAccountId
      : String(accounts[0]?.id ?? '');

  const [accountId, setAccountId] = useState(initialAccountId);
  const [name, setName] = useState(server?.name ?? '');
  const [plan, setPlan] = useState(server?.plan ?? '');
  const [ip, setIp] = useState(server?.ip ?? '');
  const [price, setPrice] = useState(
    server?.price !== null && server?.price !== undefined ? String(server.price) : '',
  );
  const [currency, setCurrency] = useState(server?.currency ?? 'RUB');
  const [cycle, setCycle] = useState(server?.cycle ?? 'monthly');
  const [discount, setDiscount] = useState(
    server?.discount_pct !== null && server?.discount_pct !== undefined
      ? String(server.discount_pct)
      : '',
  );
  const [note, setNote] = useState(server?.note ?? '');
  const initialChargeDate = server?.next_charge_at ? server.next_charge_at.slice(0, 10) : '';
  const [chargeDate, setChargeDate] = useState(initialChargeDate);
  const [archived, setArchived] = useState(server?.archived ?? false);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);

    const trimmedName = name.trim();
    const trimmedPlan = plan.trim();
    const trimmedIp = ip.trim();
    const trimmedNote = note.trim();
    const trimmedCurrency = currency.trim() || 'RUB';

    if (!accountId) {
      setError('Выберите аккаунт');
      return;
    }
    if (!trimmedName) {
      setError('Укажите название сервера');
      return;
    }
    if (!trimmedPlan) {
      setError('Укажите тарифный план');
      return;
    }

    let parsedPrice: number | null = null;
    if (price.trim() !== '') {
      parsedPrice = Number(price);
      if (!Number.isFinite(parsedPrice) || parsedPrice < 0) {
        setError('Укажите корректную цену');
        return;
      }
    }

    let parsedDiscount: number | null = null;
    if (discount.trim() !== '') {
      parsedDiscount = Number(discount);
      if (!Number.isFinite(parsedDiscount) || parsedDiscount < 0 || parsedDiscount > 100) {
        setError('Скидка должна быть числом от 0 до 100');
        return;
      }
    }

    const trimmedChargeDate = chargeDate.trim();
    const nextChargeAt = trimmedChargeDate ? `${trimmedChargeDate}T12:00:00Z` : null;

    setSaving(true);
    try {
      if (server) {
        const payload: ServerPatch = {};
        if (Number(accountId) !== server.account_id) {
          payload.account_id = Number(accountId);
        }
        if (trimmedName !== server.name) {
          payload.name = trimmedName;
        }
        if (trimmedPlan !== server.plan) {
          payload.plan = trimmedPlan;
        }
        if (trimmedIp !== (server.ip ?? '')) {
          payload.ip = trimmedIp;
        }
        if (parsedPrice !== server.price) {
          payload.price = parsedPrice;
        }
        if (trimmedCurrency !== server.currency) {
          payload.currency = trimmedCurrency;
        }
        if (cycle !== server.cycle) {
          payload.cycle = cycle;
        }
        if (parsedDiscount !== server.discount_pct) {
          payload.discount_pct = parsedDiscount;
        }
        if (trimmedNote !== (server.note ?? '')) {
          payload.note = trimmedNote;
        }
        if (trimmedChargeDate !== initialChargeDate) {
          payload.next_charge_at = nextChargeAt;
        }
        if (archived !== server.archived) {
          payload.archived = archived;
        }
        if (Object.keys(payload).length > 0) {
          await patch<Server>(`/servers/${server.id}`, payload);
        }
      } else {
        const payload: ServerCreate = {
          account_id: Number(accountId),
          name: trimmedName,
          plan: trimmedPlan,
          currency: trimmedCurrency,
          cycle,
          next_charge_at: nextChargeAt,
        };
        if (trimmedIp) {
          payload.ip = trimmedIp;
        }
        if (parsedPrice !== null) {
          payload.price = parsedPrice;
        }
        if (parsedDiscount !== null) {
          payload.discount_pct = parsedDiscount;
        }
        if (trimmedNote) {
          payload.note = trimmedNote;
        }
        await post<Server>('/servers', payload);
      }
      onSaved();
    } catch (err) {
      setError(errorMessage(err));
      setSaving(false);
    }
  };

  const cycleList = cycleOptions.includes(cycle) ? cycleOptions : [...cycleOptions, cycle];

  return (
    <Modal title={isEdit ? 'Редактировать сервер' : 'Добавить сервер'} onClose={onClose}>
      <form onSubmit={handleSubmit} className="form-stack">
        {error && <div className="alert alert-error">{error}</div>}

        <div className="form-row">
          <div className="form-field">
            <label htmlFor="server-account">Аккаунт</label>
            <select
              id="server-account"
              value={accountId}
              onChange={(event) => setAccountId(event.target.value)}
              required
            >
              {accounts.length === 0 && <option value="">Нет аккаунтов</option>}
              {accounts.map((account) => (
                <option key={account.id} value={account.id}>
                  {account.name}
                </option>
              ))}
            </select>
          </div>
          <div className="form-field">
            <label htmlFor="server-name">Название</label>
            <input
              id="server-name"
              type="text"
              value={name}
              onChange={(event) => setName(event.target.value)}
              required
              autoFocus
            />
          </div>
        </div>

        <div className="form-row">
          <div className="form-field">
            <label htmlFor="server-plan">Тарифный план</label>
            <input
              id="server-plan"
              type="text"
              value={plan}
              onChange={(event) => setPlan(event.target.value)}
              required
            />
          </div>
          <div className="form-field">
            <label htmlFor="server-ip">IP-адрес</label>
            <input
              id="server-ip"
              type="text"
              value={ip}
              onChange={(event) => setIp(event.target.value)}
            />
          </div>
        </div>

        <div className="form-row">
          <div className="form-field">
            <label htmlFor="server-price">Цена</label>
            <input
              id="server-price"
              type="number"
              step="0.01"
              min="0"
              value={price}
              onChange={(event) => setPrice(event.target.value)}
            />
          </div>
          <div className="form-field">
            <label htmlFor="server-currency">Валюта</label>
            <input
              id="server-currency"
              type="text"
              value={currency}
              onChange={(event) => setCurrency(event.target.value)}
              required
              placeholder="RUB"
            />
          </div>
        </div>

        <div className="form-row">
          <div className="form-field">
            <label htmlFor="server-cycle">Цикл оплаты</label>
            <select
              id="server-cycle"
              value={cycle}
              onChange={(event) => setCycle(event.target.value)}
            >
              {cycleList.map((option) => (
                <option key={option} value={option}>
                  {cycleLabel(option)}
                </option>
              ))}
            </select>
          </div>
          <div className="form-field">
            <label htmlFor="server-discount">Скидка, %</label>
            <input
              id="server-discount"
              type="number"
              step="0.1"
              min="0"
              max="100"
              value={discount}
              onChange={(event) => setDiscount(event.target.value)}
            />
          </div>
        </div>

        <div className="form-field">
          <label htmlFor="server-next-charge">Дата следующего списания</label>
          <input
            id="server-next-charge"
            type="date"
            value={chargeDate}
            onChange={(event) => setChargeDate(event.target.value)}
          />
        </div>

        <div className="form-field">
          <label htmlFor="server-note">Заметка</label>
          <textarea
            id="server-note"
            rows={3}
            value={note}
            onChange={(event) => setNote(event.target.value)}
          />
        </div>

        {isEdit && (
          <label className="checkbox-field">
            <input
              type="checkbox"
              checked={archived}
              onChange={(event) => setArchived(event.target.checked)}
            />
            <span>Архивный сервер</span>
          </label>
        )}

        <div className="form-actions">
          <button type="button" className="btn" onClick={onClose} disabled={saving}>
            Отмена
          </button>
          <button type="submit" className="btn btn-primary" disabled={saving}>
            {saving ? 'Сохранение…' : isEdit ? 'Сохранить' : 'Добавить'}
          </button>
        </div>
      </form>
    </Modal>
  );
}
