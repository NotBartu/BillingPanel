import { Fragment, useCallback, useEffect, useState, type FormEvent } from 'react';
import { del, errorMessage, get, patch, post } from '../api';
import {
  fmtDate,
  fmtMoney,
  fmtRelativeDay,
  sourceLabel,
  toDateTimeLocalValue,
} from '../format';
import { Modal } from '../Modal';
import type {
  Account,
  AccountCreate,
  AccountPatch,
  Provider,
  Snapshot,
  SnapshotCreate,
  SyncResult,
} from '../types';

export default function AccountsPage() {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [providers, setProviders] = useState<Provider[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<Account | null>(null);
  const [snapshotAccount, setSnapshotAccount] = useState<Account | null>(null);

  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [snapshots, setSnapshots] = useState<Record<number, Snapshot[]>>({});
  const [snapshotsLoading, setSnapshotsLoading] = useState<Record<number, boolean>>({});
  const [snapshotErrors, setSnapshotErrors] = useState<Record<number, string | null>>({});

  const [syncing, setSyncing] = useState<Record<number, boolean>>({});
  const [syncMessages, setSyncMessages] = useState<Record<number, string | null>>({});
  const [syncErrors, setSyncErrors] = useState<Record<number, string | null>>({});

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    Promise.all([get<Account[]>('/accounts'), get<Provider[]>('/providers')])
      .then(([accountList, providerList]) => {
        if (!cancelled) {
          setAccounts(accountList);
          setProviders(providerList);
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
  }, [version]);

  const loadSnapshots = useCallback(async (accountId: number) => {
    setSnapshotsLoading((prev) => ({ ...prev, [accountId]: true }));
    setSnapshotErrors((prev) => ({ ...prev, [accountId]: null }));
    try {
      const list = await get<Snapshot[]>(`/accounts/${accountId}/snapshots?limit=100`);
      setSnapshots((prev) => ({ ...prev, [accountId]: list }));
    } catch (err) {
      setSnapshotErrors((prev) => ({ ...prev, [accountId]: errorMessage(err) }));
    } finally {
      setSnapshotsLoading((prev) => ({ ...prev, [accountId]: false }));
    }
  }, []);

  const toggleHistory = (accountId: number) => {
    if (expandedId === accountId) {
      setExpandedId(null);
      return;
    }
    setExpandedId(accountId);
    void loadSnapshots(accountId);
  };

  const handleDelete = async (account: Account) => {
    if (!window.confirm(`Удалить аккаунт «${account.name}»?`)) {
      return;
    }
    try {
      await del(`/accounts/${account.id}`);
      if (expandedId === account.id) {
        setExpandedId(null);
      }
      setVersion((value) => value + 1);
    } catch (err) {
      window.alert(errorMessage(err));
    }
  };

  const handleSnapshotSaved = (accountId: number) => {
    setSnapshotAccount(null);
    setVersion((value) => value + 1);
    if (expandedId === accountId) {
      void loadSnapshots(accountId);
    }
  };

  const handleSync = async (account: Account) => {
    setSyncing((prev) => ({ ...prev, [account.id]: true }));
    setSyncMessages((prev) => ({ ...prev, [account.id]: null }));
    setSyncErrors((prev) => ({ ...prev, [account.id]: null }));
    try {
      const result = await post<SyncResult>(`/accounts/${account.id}/sync`);
      setVersion((value) => value + 1);
      if (result.error) {
        setSyncErrors((prev) => ({ ...prev, [account.id]: result.error }));
      } else {
        const parts: string[] = [];
        if (result.balance !== null) {
          parts.push(`баланс: ${fmtMoney(result.balance, account.currency)}`);
        }
        if (result.transactions_added > 0) {
          parts.push(`+${result.transactions_added} транзакций`);
        }
        setSyncMessages((prev) => ({
          ...prev,
          [account.id]: parts.join(', ') || 'синхронизировано',
        }));
      }
    } catch (err) {
      setSyncErrors((prev) => ({ ...prev, [account.id]: errorMessage(err) }));
    } finally {
      setSyncing((prev) => ({ ...prev, [account.id]: false }));
    }
  };

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>Аккаунты</h1>
          <p className="page-subtitle">Хостинг-провайдеры и их балансы</p>
        </div>
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => {
            setEditing(null);
            setCreating(true);
          }}
          disabled={loading}
        >
          Добавить аккаунт
        </button>
      </div>

      {error && <div className="alert alert-error">{error}</div>}

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Провайдер</th>
              <th>Название</th>
              <th>Заметка</th>
              <th className="align-right">Последний баланс</th>
              <th className="align-right">Действия</th>
            </tr>
          </thead>
          <tbody>
            {loading && accounts.length === 0 ? (
              <tr>
                <td colSpan={5} className="empty-cell">
                  Загрузка…
                </td>
              </tr>
            ) : accounts.length === 0 ? (
              <tr>
                <td colSpan={5} className="empty-cell">
                  Аккаунтов пока нет
                </td>
              </tr>
            ) : (
              accounts.map((account) => (
                <Fragment key={account.id}>
                  <tr>
                    <td>
                      <div>{account.provider_name}</div>
                      <div className="cell-sub">{account.provider_slug}</div>
                    </td>
                    <td>
                      <div className="name-cell">
                        <span className="strong">{account.name}</span>
                        {account.archived && <span className="badge badge-archived">архив</span>}
                      </div>
                    </td>
                    <td>
                      {account.note ? (
                        <span className="note-text">{account.note}</span>
                      ) : (
                        <span className="muted">—</span>
                      )}
                    </td>
                    <td className="align-right">
                      {account.last_balance === null ? (
                        <span className="muted">—</span>
                      ) : (
                        <>
                          <div className="strong">
                            {fmtMoney(account.last_balance, account.currency)}
                          </div>
                          {account.last_balance_at && (
                            <div
                              className="cell-sub"
                              title={fmtDate(account.last_balance_at)}
                            >
                              {fmtRelativeDay(account.last_balance_at)}
                            </div>
                          )}
                        </>
                      )}
                      {account.last_sync_at && (
                        <div className="cell-sub" title={fmtDate(account.last_sync_at)}>
                          Синхр.: {fmtDate(account.last_sync_at)}
                        </div>
                      )}
                      {account.last_sync_error && (
                        <div
                          className="cell-sub sync-error"
                          title={account.last_sync_error}
                        >
                          {account.last_sync_error}
                        </div>
                      )}
                    </td>
                    <td>
                      <div className="action-group">
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => setSnapshotAccount(account)}
                        >
                          Баланс
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => void handleSync(account)}
                          disabled={syncing[account.id]}
                        >
                          {syncing[account.id] ? '…' : 'Синхронизировать'}
                        </button>
                        <button
                          type="button"
                          className={`btn btn-sm${expandedId === account.id ? ' btn-active' : ''}`}
                          onClick={() => toggleHistory(account.id)}
                        >
                          {expandedId === account.id ? 'Скрыть' : 'История'}
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => {
                            setCreating(false);
                            setEditing(account);
                          }}
                        >
                          Изменить
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm btn-danger"
                          onClick={() => void handleDelete(account)}
                        >
                          Удалить
                        </button>
                      </div>
                      {syncErrors[account.id] && (
                        <div
                          className="sync-message sync-error"
                          title={syncErrors[account.id] ?? undefined}
                        >
                          {syncErrors[account.id]}
                        </div>
                      )}
                      {syncMessages[account.id] && (
                        <div className="sync-message sync-success">
                          {syncMessages[account.id]}
                        </div>
                      )}
                    </td>
                  </tr>
                  {expandedId === account.id && (
                    <tr className="history-row">
                      <td colSpan={5}>
                        <div className="history-panel">
                          <div className="history-head">
                            <span className="strong">История баланса — {account.name}</span>
                            <span className="muted">последние 100 снимков</span>
                          </div>
                          {snapshotsLoading[account.id] ? (
                            <div className="muted">Загрузка…</div>
                          ) : snapshotErrors[account.id] ? (
                            <div className="alert alert-error">{snapshotErrors[account.id]}</div>
                          ) : (snapshots[account.id]?.length ?? 0) === 0 ? (
                            <div className="muted">Снимков пока нет</div>
                          ) : (
                            <table className="mini-table">
                              <thead>
                                <tr>
                                  <th>Дата</th>
                                  <th className="align-right">Значение</th>
                                  <th>Источник</th>
                                </tr>
                              </thead>
                              <tbody>
                                {(snapshots[account.id] ?? []).map((snapshot) => (
                                  <tr key={snapshot.id}>
                                    <td>{fmtDate(snapshot.taken_at)}</td>
                                    <td className="align-right strong">
                                      {fmtMoney(snapshot.value, snapshot.currency)}
                                    </td>
                                    <td>
                                      <span className="badge badge-source">
                                        {sourceLabel(snapshot.source)}
                                      </span>
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          )}
                        </div>
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))
            )}
          </tbody>
        </table>
      </div>

      {(creating || editing) && (
        <AccountModal
          providers={providers}
          account={editing}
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

      {snapshotAccount && (
        <SnapshotModal
          account={snapshotAccount}
          onClose={() => setSnapshotAccount(null)}
          onSaved={handleSnapshotSaved}
        />
      )}
    </div>
  );
}

interface AccountModalProps {
  providers: Provider[];
  account: Account | null;
  onClose: () => void;
  onSaved: () => void;
}

function AccountModal({ providers, account, onClose, onSaved }: AccountModalProps) {
  const isEdit = account !== null;
  const [providerId, setProviderId] = useState(
    account ? String(account.provider_id) : String(providers[0]?.id ?? ''),
  );
  const [name, setName] = useState(account?.name ?? '');
  const [note, setNote] = useState(account?.note ?? '');
  const [alertBalance, setAlertBalance] = useState(
    account?.alert_balance_rub !== null && account?.alert_balance_rub !== undefined
      ? String(account.alert_balance_rub)
      : '',
  );
  const [alertDays, setAlertDays] = useState(
    account?.alert_days_left !== null && account?.alert_days_left !== undefined
      ? String(account.alert_days_left)
      : '',
  );
  const [currency, setCurrency] = useState(account?.currency ?? 'RUB');
  const [archived, setArchived] = useState(account?.archived ?? false);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    const trimmedName = name.trim();
    if (!trimmedName) {
      setError('Укажите название аккаунта');
      return;
    }
    if (!account && !providerId) {
      setError('Выберите провайдера');
      return;
    }

    setSaving(true);
    try {
      if (account) {
        let parsedAlertBalance: number | null = null;
        if (alertBalance.trim() !== '') {
          parsedAlertBalance = Number(alertBalance);
          if (!Number.isFinite(parsedAlertBalance) || parsedAlertBalance < 0) {
            setError('Укажите корректный порог баланса');
            setSaving(false);
            return;
          }
        }
        let parsedAlertDays: number | null = null;
        if (alertDays.trim() !== '') {
          parsedAlertDays = Number(alertDays);
          if (!Number.isFinite(parsedAlertDays) || parsedAlertDays < 0) {
            setError('Укажите корректный порог дней');
            setSaving(false);
            return;
          }
        }
        const payload: AccountPatch = {
          name: trimmedName,
          note: note.trim(),
          archived,
          alert_balance_rub: parsedAlertBalance,
          alert_days_left: parsedAlertDays,
        };
        await patch<Account>(`/accounts/${account.id}`, payload);
      } else {
        const payload: AccountCreate = {
          provider_id: Number(providerId),
          name: trimmedName,
          currency: currency.trim() || 'RUB',
        };
        const trimmedNote = note.trim();
        if (trimmedNote) {
          payload.note = trimmedNote;
        }
        await post<Account>('/accounts', payload);
      }
      onSaved();
    } catch (err) {
      setError(errorMessage(err));
      setSaving(false);
    }
  };

  return (
    <Modal title={isEdit ? 'Редактировать аккаунт' : 'Добавить аккаунт'} onClose={onClose}>
      <form onSubmit={handleSubmit} className="form-stack">
        {error && <div className="alert alert-error">{error}</div>}

        <div className="form-field">
          <label htmlFor="account-provider">Провайдер</label>
          <select
            id="account-provider"
            value={providerId}
            onChange={(event) => setProviderId(event.target.value)}
            disabled={isEdit}
            required
          >
            {providers.length === 0 && <option value="">Нет доступных провайдеров</option>}
            {account && !providers.some((provider) => String(provider.id) === providerId) && (
              <option value={providerId}>{account.provider_name}</option>
            )}
            {providers.map((provider) => (
              <option key={provider.id} value={provider.id}>
                {provider.name} ({provider.slug})
              </option>
            ))}
          </select>
          {isEdit && <span className="field-hint">Провайдера нельзя изменить после создания</span>}
        </div>

        <div className="form-field">
          <label htmlFor="account-name">Название</label>
          <input
            id="account-name"
            type="text"
            value={name}
            onChange={(event) => setName(event.target.value)}
            required
            autoFocus
          />
        </div>

        <div className="form-field">
          <label htmlFor="account-note">Заметка</label>
          <textarea
            id="account-note"
            rows={3}
            value={note}
            onChange={(event) => setNote(event.target.value)}
          />
        </div>

        {isEdit && (
          <>
            <div className="form-field">
              <label htmlFor="account-alert-balance">Порог баланса</label>
              <input
                id="account-alert-balance"
                type="number"
                step="0.01"
                min="0"
                value={alertBalance}
                onChange={(event) => setAlertBalance(event.target.value)}
                placeholder="по умолчанию (из настроек)"
              />
            </div>

            <div className="form-field">
              <label htmlFor="account-alert-days">Порог дней</label>
              <input
                id="account-alert-days"
                type="number"
                step="0.1"
                min="0"
                value={alertDays}
                onChange={(event) => setAlertDays(event.target.value)}
                placeholder="по умолчанию"
              />
            </div>
          </>
        )}

        <div className="form-field">
          <label htmlFor="account-currency">Валюта</label>
          <input
            id="account-currency"
            type="text"
            value={currency}
            onChange={(event) => setCurrency(event.target.value)}
            disabled={isEdit}
            required
            placeholder="RUB"
          />
          <span className="field-hint">
            {isEdit ? 'Валюту нельзя изменить после создания' : 'Например, RUB, USD или EUR'}
          </span>
        </div>

        {isEdit && (
          <label className="checkbox-field">
            <input
              type="checkbox"
              checked={archived}
              onChange={(event) => setArchived(event.target.checked)}
            />
            <span>Архивный аккаунт</span>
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

interface SnapshotModalProps {
  account: Account;
  onClose: () => void;
  onSaved: (accountId: number) => void;
}

function SnapshotModal({ account, onClose, onSaved }: SnapshotModalProps) {
  const [value, setValue] = useState('');
  const [takenAt, setTakenAt] = useState(toDateTimeLocalValue(new Date()));
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    const numericValue = Number(value);
    if (value.trim() === '' || !Number.isFinite(numericValue)) {
      setError('Укажите корректное значение баланса');
      return;
    }
    const date = new Date(takenAt);
    if (!takenAt || Number.isNaN(date.getTime())) {
      setError('Укажите корректную дату и время');
      return;
    }

    setSaving(true);
    try {
      const payload: SnapshotCreate = {
        value: numericValue,
        currency: account.currency,
        taken_at: date.toISOString(),
        source: 'manual',
      };
      await post<Snapshot>(`/accounts/${account.id}/snapshots`, payload);
      onSaved(account.id);
    } catch (err) {
      setError(errorMessage(err));
      setSaving(false);
    }
  };

  return (
    <Modal title="Снимок баланса" onClose={onClose}>
      <form onSubmit={handleSubmit} className="form-stack">
        {error && <div className="alert alert-error">{error}</div>}

        <div className="info-line">
          Аккаунт: <strong>{account.name}</strong>
        </div>

        <div className="form-field">
          <label htmlFor="snapshot-value">Значение баланса ({account.currency})</label>
          <input
            id="snapshot-value"
            type="number"
            step="0.01"
            value={value}
            onChange={(event) => setValue(event.target.value)}
            required
            autoFocus
          />
        </div>

        <div className="form-field">
          <label htmlFor="snapshot-taken-at">Дата и время</label>
          <input
            id="snapshot-taken-at"
            type="datetime-local"
            value={takenAt}
            onChange={(event) => setTakenAt(event.target.value)}
            required
          />
        </div>

        <div className="form-field">
          <label htmlFor="snapshot-source">Источник</label>
          <input id="snapshot-source" type="text" value="вручную (manual)" disabled readOnly />
        </div>

        <div className="form-actions">
          <button type="button" className="btn" onClick={onClose} disabled={saving}>
            Отмена
          </button>
          <button type="submit" className="btn btn-primary" disabled={saving}>
            {saving ? 'Сохранение…' : 'Сохранить'}
          </button>
        </div>
      </form>
    </Modal>
  );
}
