export interface User {
  username: string;
}

export interface Provider {
  id: number;
  slug: string;
  name: string;
  kind: string;
}

export interface Forecast {
  account_id: number;
  avg_daily_charge: number | null;
  days_left: number | null;
  depletion_date: string | null;
  recommended_topup_30d: number | null;
  currency: string;
  balance: number | null;
}

export interface Account {
  id: number;
  provider_id: number;
  provider_slug: string;
  provider_name: string;
  name: string;
  note: string | null;
  currency: string;
  archived: boolean;
  created_at: string;
  last_balance: number | null;
  last_balance_at: string | null;
  last_sync_at: string | null;
  last_sync_error: string | null;
  alert_balance_rub: number | null;
  alert_days_left: number | null;
  forecast: Forecast | null;
}

export interface SyncResult {
  account_id: number;
  balance: number | null;
  snapshots_added: number;
  transactions_added: number;
  error: string | null;
}

export interface Snapshot {
  id: number;
  account_id: number;
  value: number;
  currency: string;
  taken_at: string;
  source: string;
}

export interface Server {
  id: number;
  account_id: number;
  name: string;
  plan: string;
  ip: string | null;
  price: number | null;
  currency: string;
  cycle: string;
  discount_pct: number | null;
  note: string | null;
  next_charge_at: string | null;
  archived: boolean;
  created_at: string;
  spend_30d: number | null;
}

export type TransactionKind = 'topup' | 'charge';
export type TransactionSource = 'manual' | 'api' | 'email';

export interface Transaction {
  id: number;
  account_id: number;
  account_name: string;
  provider_slug: string;
  server_id: number | null;
  server_name: string | null;
  kind: TransactionKind;
  amount: number;
  currency: string;
  happened_at: string;
  source: TransactionSource;
  external_id: string | null;
  note: string | null;
}

export interface Dashboard {
  month_label: string;
  month_topups: number;
  month_charges: number;
  month_net: number;
  accounts_count: number;
  servers_count: number;
  accounts: Account[];
  recent_transactions: Transaction[];
}

export interface DailyPoint {
  date: string;
  charges: number;
  topups: number;
}

export interface DailyResponse {
  days: DailyPoint[];
}

export interface AccountCreate {
  provider_id: number;
  name: string;
  note?: string;
  currency?: string;
}

export interface AccountPatch {
  name?: string;
  note?: string;
  archived?: boolean;
  alert_balance_rub?: number | null;
  alert_days_left?: number | null;
}

export interface SnapshotCreate {
  value: number;
  currency?: string;
  taken_at?: string;
  source?: 'manual';
}

export interface ServerCreate {
  account_id: number;
  name: string;
  plan: string;
  ip?: string;
  price?: number | null;
  currency?: string;
  cycle?: string;
  discount_pct?: number | null;
  note?: string;
  next_charge_at?: string | null;
}

export interface ServerPatch {
  account_id?: number;
  name?: string;
  plan?: string;
  ip?: string;
  price?: number | null;
  currency?: string;
  cycle?: string;
  discount_pct?: number | null;
  note?: string;
  next_charge_at?: string | null;
  archived?: boolean;
}

export interface TransactionCreate {
  account_id: number;
  server_id?: number | null;
  kind: TransactionKind;
  amount: number;
  currency?: string;
  happened_at?: string;
  source?: 'manual';
  external_id?: string;
  note?: string;
}

export interface TransactionPatch {
  server_id?: number | null;
  kind?: TransactionKind;
  amount?: number;
  currency?: string;
  happened_at?: string;
  note?: string;
}
