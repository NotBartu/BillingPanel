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

const monthNames = [
  'январь',
  'февраль',
  'март',
  'апрель',
  'май',
  'июнь',
  'июль',
  'август',
  'сентябрь',
  'октябрь',
  'ноябрь',
  'декабрь',
];

export function fmtMonthLabel(label: string): string {
  const match = /^(\d{4})-(\d{2})$/.exec(label);
  if (!match) {
    return label;
  }
  const year = Number(match[1]);
  const monthIndex = Number(match[2]) - 1;
  if (monthIndex < 0 || monthIndex > 11) {
    return label;
  }
  return `${monthNames[monthIndex]} ${year}`;
}

export function fmtShortDate(iso: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (match) {
    return `${match[3]}.${match[2]}`;
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return '—';
  }
  return `${String(date.getDate()).padStart(2, '0')}.${String(date.getMonth() + 1).padStart(2, '0')}`;
}

export function daysUntil(iso: string): number | null {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return null;
  }
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const target = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  return Math.round((target.getTime() - today.getTime()) / 86_400_000);
}

export function chargeToneClass(iso: string): string {
  const diff = daysUntil(iso);
  if (diff === null) {
    return 'tone-muted';
  }
  if (diff <= 1) {
    return 'tone-danger';
  }
  if (diff <= 3) {
    return 'tone-warn';
  }
  return 'tone-muted';
}

export function daysLeftToneClass(daysLeft: number): string {
  if (daysLeft <= 3) {
    return 'tone-danger';
  }
  if (daysLeft <= 7) {
    return 'tone-warn';
  }
  return 'tone-success';
}

export function fmtCompactMoney(value: number): string {
  const abs = Math.abs(value);
  if (abs >= 1_000_000) {
    return `${(value / 1_000_000).toLocaleString('ru-RU', { maximumFractionDigits: 1 })} млн`;
  }
  if (abs >= 10_000) {
    return `${Math.round(value / 1000).toLocaleString('ru-RU')} тыс.`;
  }
  return Math.round(value).toLocaleString('ru-RU');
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
