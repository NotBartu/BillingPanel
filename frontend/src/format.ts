import type { TransactionSource } from './types';

const moneyFormatters = new Map<string, Intl.NumberFormat>();

function normalizeCurrency(currency?: string | null): string {
  const value = (currency ?? 'RUB').trim();
  if (!value || value === '₽' || value.toLowerCase() === 'rub' || value.toLowerCase() === 'руб.') {
    return 'RUB';
  }
  return value.toUpperCase();
}

export function fmtMoney(value: number, currency?: string | null): string {
  const code = normalizeCurrency(currency);
  let formatter = moneyFormatters.get(code);
  if (!formatter) {
    try {
      formatter = new Intl.NumberFormat('ru-RU', {
        style: 'currency',
        currency: code,
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      });
    } catch {
      return `${value.toFixed(2).replace('.', ',')} ${currency ?? '₽'}`;
    }
    moneyFormatters.set(code, formatter);
  }
  return formatter.format(value);
}

const dateTimeFormatter = new Intl.DateTimeFormat('ru-RU', {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
});

export function fmtDate(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return '—';
  }
  return dateTimeFormatter.format(date).replace(/\s*г\.,/, ',');
}

export function fmtRelativeDay(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return '—';
  }
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const target = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  const diffDays = Math.round((today.getTime() - target.getTime()) / 86_400_000);

  if (diffDays === 0) {
    return 'сегодня';
  }
  if (diffDays === 1) {
    return 'вчера';
  }
  if (diffDays > 1) {
    return `${diffDays} дн. назад`;
  }
  return fmtDate(iso);
}

export function chargeHint(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return '—';
  }
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const target = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  const diffDays = Math.round((target.getTime() - today.getTime()) / 86_400_000);

  if (diffDays === 0) {
    return 'сегодня';
  }
  if (diffDays > 0) {
    return `через ${diffDays} дн.`;
  }
  if (diffDays === -1) {
    return 'вчера';
  }
  return `просрочено на ${-diffDays} дн.`;
}

const pad = (value: number): string => String(value).padStart(2, '0');

export function toDateTimeLocalValue(value: Date | string): string {
  const date = typeof value === 'string' ? new Date(value) : value;
  if (Number.isNaN(date.getTime())) {
    return '';
  }
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function startOfDayIso(date: string): string | null {
  const value = new Date(`${date}T00:00:00`);
  return Number.isNaN(value.getTime()) ? null : value.toISOString();
}

export function endOfDayIso(date: string): string | null {
  const value = new Date(`${date}T23:59:59.999`);
  return Number.isNaN(value.getTime()) ? null : value.toISOString();
}

export function cycleLabel(cycle: string): string {
  switch (cycle) {
    case 'balance':
      return 'Баланс (pay-as-you-go)';
    case 'monthly':
      return 'раз в месяц';
    case 'quarterly':
      return 'раз в 3 месяца';
    case 'semiannual':
      return 'раз в 6 месяцев';
    case 'annual':
      return 'раз в год';
    case 'once':
      return 'разовая оплата';
    default:
      return cycle;
  }
}

export function kindLabel(kind: 'topup' | 'charge'): string {
  return kind === 'topup' ? 'Пополнение' : 'Списание';
}

export function sourceLabel(source: TransactionSource | string): string {
  switch (source) {
    case 'manual':
      return 'вручную';
    case 'api':
      return 'API';
    case 'email':
      return 'email';
    default:
      return source;
  }
}
