import { useEffect, useState, type FormEvent } from 'react';
import { del, errorMessage, get, patch, post } from '../api';
import {
  endOfDayIso,
  fmtDate,
  fmtMoney,
  kindLabel,
  sourceLabel,
  startOfDayIso,
  toDateTimeLocalValue,
} from '../format';
import { Modal } from '../Modal';
import type {
  Account,
  Server,
  Transaction,
  TransactionCreate,
  TransactionKind,
  TransactionPatch,
} from '../types';

export default function TransactionsPage() {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [transactions, setTransactions] = useState<Transaction[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  const [accountFilter, setAccountFilter] = useState('');
  const [kindFilter, setKindFilter] = useState('');
  const [sourceFilter, setSourceFilter] = useState('');
  const [fromDate, setFromDate] = useState('');
  const [toDate, setToDate] = useState('');

  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<Transaction | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);

    const params = new URLSearchParams();
    if (accountFilter) {
      params.set('account_id', accountFilter);
    }
    if (kindFilter) {
      params.set('kind', kindFilter);
    }
    if (sourceFilter) {
      params.set('source', sourceFilter);
    }
    if (fromDate) {
      const fromIso = startOfDayIso(fromDate);
      if (fromIso) {
        params.set('from', fromIso);
      }
    }
    if (toDate) {
      const toIso = endOfDayIso(toDate);
      if (toIso) {
        params.set('to', toIso);
      }
    }
    const query = params.toString();
    const transactionPath = `/transactions${query ? `?${query}` : ''}`;

    Promise.all([get<Account[]>('/accounts'), get<Transaction[]>(transactionPath)])
      .then(([accountList, transactionList]) => {
        if (!cancelled) {
          setAccounts(accountList);
          setTransactions(transactionList);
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
  }, [accountFilter, kindFilter, sourceFilter, fromDate, toDate, version]);

  const hasFilters = Boolean(accountFilter || kindFilter || sourceFilter || fromDate || toDate);

  const resetFilters = () => {
    setAccountFilter('');
    setKindFilter('');
    setSourceFilter('');
    setFromDate('');
    setToDate('');
    setTransactions([]);
  };

  const handleDelete = async (transaction: Transaction) => {
    if (!window.confirm(`Удалить транзакцию от ${fmtDate(transaction.happened_at)}?`)) {
      return;
    }
    try {
      await del(`/transactions/${transaction.id}`);
      setVersion((value) => value + 1);
    } catch (err) {
      window.alert(errorMessage(err));
    }
  };

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>Транзакции</h1>
          <p className="page-subtitle">Пополнения и списания по аккаунтам</p>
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
          Добавить транзакцию
        </button>
      </div>

      <div className="card filters-panel">
        <div className="form-field">
          <label htmlFor="tx-filter-account">Аккаунт</label>
          <select
            id="tx-filter-account"
            value={accountFilter}
            onChange={(event) => {
              setTransactions([]);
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
        </div>

        <div className="form-field">
          <label htmlFor="tx-filter-kind">Тип</label>
          <select
            id="tx-filter-kind"
            value={kindFilter}
            onChange={(event) => {
              setTransactions([]);
              setKindFilter(event.target.value);
            }}
          >
            <option value="">все</option>
            <option value="topup">пополнение</option>
            <option value="charge">списание</option>
          </select>
        </div>

        <div className="form-field">
          <label htmlFor="tx-filter-source">Источник</label>
          <select
            id="tx-filter-source"
            value={sourceFilter}
            onChange={(event) => {
              setTransactions([]);
              setSourceFilter(event.target.value);
            }}
          >
            <option value="">все</option>
            <option value="manual">вручную</option>
            <option value="api">API</option>
            <option value="email">email</option>
          </select>
        </div>

        <div className="form-field">
          <label htmlFor="tx-filter-from">Дата с</label>
          <input
            id="tx-filter-from"
            type="date"
            value={fromDate}
            onChange={(event) => {
              setTransactions([]);
              setFromDate(event.target.value);
            }}
          />
        </div>

        <div className="form-field">
          <label htmlFor="tx-filter-to">Дата по</label>
          <input
            id="tx-filter-to"
            type="date"
            value={toDate}
            onChange={(event) => {
              setTransactions([]);
              setToDate(event.target.value);
            }}
          />
        </div>

        <div className="filter-actions">
          <button type="button" className="btn btn-ghost" onClick={resetFilters} disabled={!hasFilters}>
            Сбросить
          </button>
        </div>
      </div>

      {error && <div className="alert alert-error">{error}</div>}

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Дата</th>
              <th>Аккаунт</th>
              <th>Сервер</th>
              <th>Тип</th>
              <th className="align-right">Сумма</th>
              <th>Источник</th>
              <th>Заметка</th>
              <th className="align-right">Действия</th>
            </tr>
          </thead>
          <tbody>
            {loading && transactions.length === 0 ? (
              <tr>
                <td colSpan={8} className="empty-cell">
                  Загрузка…
                </td>
              </tr>
            ) : transactions.length === 0 ? (
              <tr>
                <td colSpan={8} className="empty-cell">
                  Транзакций не найдено
                </td>
              </tr>
            ) : (
              transactions.map((tx) => (
                <tr key={tx.id}>
                  <td className="nowrap">{fmtDate(tx.happened_at)}</td>
                  <td>{tx.account_name}</td>
                  <td>
                    {tx.server_name ? tx.server_name : <span className="muted">—</span>}
                  </td>
                  <td>
                    <span className={`badge ${tx.kind === 'topup' ? 'badge-green' : 'badge-red'}`}>{kindLabel(tx.kind)}</span>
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
                    <span className={`badge ${tx.source === 'api' ? 'badge-blue' : tx.source === 'email' ? 'badge-amber' : 'badge-gray'}`}>
                      {sourceLabel(tx.source)}
                    </span>
                  </td>
                  <td>
                    {tx.note ? (
                      <span className="note-text">{tx.note}</span>
                    ) : (
                      <span className="muted">—</span>
                    )}
                  </td>
                  <td>
                    <div className="action-group">
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => {
                          setCreating(false);
                          setEditing(tx);
                        }}
                      >
                        Изменить
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm btn-danger"
                        onClick={() => void handleDelete(tx)}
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
        <TransactionModal
          accounts={accounts}
          transaction={editing}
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

interface TransactionModalProps {
  accounts: Account[];
  transaction: Transaction | null;
  defaultAccountId: string;
  onClose: () => void;
  onSaved: () => void;
}

function TransactionModal({
  accounts,
  transaction,
  defaultAccountId,
  onClose,
  onSaved,
}: TransactionModalProps) {
  const isEdit = transaction !== null;
  const initialAccountId = transaction
    ? String(transaction.account_id)
    : defaultAccountId && accounts.some((account) => String(account.id) === defaultAccountId)
      ? defaultAccountId
      : String(accounts[0]?.id ?? '');

  const [accountId, setAccountId] = useState(initialAccountId);
  const [servers, setServers] = useState<Server[]>([]);
  const [serversLoading, setServersLoading] = useState(Boolean(initialAccountId));
  const [serversError, setServersError] = useState<string | null>(null);
  const [serverId, setServerId] = useState(
    transaction?.server_id !== null && transaction?.server_id !== undefined
      ? String(transaction.server_id)
      : '',
  );
  const [kind, setKind] = useState<TransactionKind>(transaction?.kind ?? 'topup');
  const [amount, setAmount] = useState(transaction ? String(transaction.amount) : '');
  const [happenedAt, setHappenedAt] = useState(
    transaction ? toDateTimeLocalValue(transaction.happened_at) : toDateTimeLocalValue(new Date()),
  );
  const [note, setNote] = useState(transaction?.note ?? '');
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!accountId) {
      setServers([]);
      setServersError(null);
      setServersLoading(false);
      return;
    }
    let cancelled = false;
    setServers([]);
    setServersError(null);
    setServersLoading(true);
    get<Server[]>(`/servers?account_id=${encodeURIComponent(accountId)}`)
      .then((list) => {
        if (!cancelled) {
          setServers(list);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setServersError(errorMessage(err));
        }
      })
      .finally(() => {
        if (!cancelled) {
          setServersLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [accountId]);

  const selectedAccount = accounts.find((account) => String(account.id) === accountId);
  const displayCurrency = transaction
    ? transaction.currency
    : (selectedAccount?.currency ?? 'RUB');

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);

    if (!accountId) {
      setError('Выберите аккаунт');
      return;
    }
    const numericAmount = Number(amount);
    if (amount.trim() === '' || !Number.isFinite(numericAmount) || numericAmount <= 0) {
      setError('Укажите сумму больше нуля');
      return;
    }
    const date = new Date(happenedAt);
    if (!happenedAt || Number.isNaN(date.getTime())) {
      setError('Укажите корректную дату и время');
      return;
    }

    const numericServerId = serverId ? Number(serverId) : null;
    setSaving(true);
    try {
      if (transaction) {
        const payload: TransactionPatch = {
          server_id: numericServerId,
          kind,
          amount: numericAmount,
          happened_at: date.toISOString(),
          note: note.trim(),
        };
        await patch<Transaction>(`/transactions/${transaction.id}`, payload);
      } else {
        const payload: TransactionCreate = {
          account_id: Number(accountId),
          server_id: numericServerId,
          kind,
          amount: numericAmount,
          happened_at: date.toISOString(),
          source: 'manual',
        };
        const trimmedNote = note.trim();
        if (trimmedNote) {
          payload.note = trimmedNote;
        }
        await post<Transaction>('/transactions', payload);
      }
      onSaved();
    } catch (err) {
      setError(errorMessage(err));
      setSaving(false);
    }
  };

  return (
    <Modal
      title={isEdit ? 'Редактировать транзакцию' : 'Добавить транзакцию'}
      onClose={onClose}
    >
      <form onSubmit={handleSubmit} className="form-stack">
        {error && <div className="alert alert-error">{error}</div>}

        <div className="form-row">
          <div className="form-field">
            <label htmlFor="tx-account">Аккаунт</label>
            <select
              id="tx-account"
              value={accountId}
              onChange={(event) => {
                setAccountId(event.target.value);
                setServerId('');
              }}
              disabled={isEdit}
              required
            >
              {accounts.length === 0 && <option value="">Нет аккаунтов</option>}
              {transaction && !accounts.some((account) => String(account.id) === accountId) && (
                <option value={accountId}>{transaction.account_name}</option>
              )}
              {accounts.map((account) => (
                <option key={account.id} value={account.id}>
                  {account.name}
                </option>
              ))}
            </select>
          </div>

          <div className="form-field">
            <label htmlFor="tx-server">Сервер (необязательно)</label>
            <select
              id="tx-server"
              value={serverId}
              onChange={(event) => setServerId(event.target.value)}
              disabled={serversLoading}
            >
              <option value="">Без сервера</option>
              {transaction &&
                transaction.server_id !== null &&
                !servers.some((server) => server.id === transaction.server_id) && (
                  <option value={transaction.server_id}>
                    {transaction.server_name ?? `Сервер #${transaction.server_id}`}
                  </option>
                )}
              {servers.map((server) => (
                <option key={server.id} value={server.id}>
                  {server.name}
                </option>
              ))}
            </select>
            {serversError && (
              <span className="field-hint field-error">
                Не удалось загрузить серверы: {serversError}
              </span>
            )}
          </div>
        </div>

        <div className="form-field">
          <span className="field-label">Тип операции</span>
          <div className="toggle-group" role="group" aria-label="Тип операции">
            <button
              type="button"
              className={`toggle-btn${kind === 'topup' ? ' active toggle-topup' : ''}`}
              onClick={() => setKind('topup')}
              aria-pressed={kind === 'topup'}
            >
              Пополнение
            </button>
            <button
              type="button"
              className={`toggle-btn${kind === 'charge' ? ' active toggle-charge' : ''}`}
              onClick={() => setKind('charge')}
              aria-pressed={kind === 'charge'}
            >
              Списание
            </button>
          </div>
        </div>

        <div className="form-row">
          <div className="form-field">
            <label htmlFor="tx-amount">Сумма</label>
            <input
              id="tx-amount"
              type="number"
              step="0.01"
              min="0.01"
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
              required
              autoFocus
            />
            <span className="field-hint">Валюта: {displayCurrency}</span>
          </div>
          <div className="form-field">
            <label htmlFor="tx-happened-at">Дата и время</label>
            <input
              id="tx-happened-at"
              type="datetime-local"
              value={happenedAt}
              onChange={(event) => setHappenedAt(event.target.value)}
              required
            />
          </div>
        </div>

        <div className="form-field">
          <label htmlFor="tx-note">Заметка</label>
          <textarea
            id="tx-note"
            rows={3}
            value={note}
            onChange={(event) => setNote(event.target.value)}
          />
        </div>

        <div className="form-field">
          <label htmlFor="tx-source">Источник</label>
          <input
            id="tx-source"
            type="text"
            value={sourceLabel(transaction ? transaction.source : 'manual')}
            disabled
            readOnly
          />
        </div>

        <div className="form-actions">
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={saving}>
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
