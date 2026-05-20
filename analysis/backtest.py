import argparse
import os
import sys

import numpy as np
import pandas as pd
from tqdm import tqdm

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from common.basic_info import STOCKING_DAILY_DB_PATH
from common.daily_store import (
    connect_daily_db,
    list_daily_codes,
    read_daily_for_code_between,
)


TRADE_COLUMNS = [
    'ts_code', 'signal_date', 'entry_date', 'exit_date', 'holding_bars',
    'holding_calendar_days', 'signal_close', 'ma5', 'entry_open',
    'exit_close', 'gross_return', 'net_return', 'pct_chg_at_signal',
    'vol_at_signal', 'amount_at_signal', 'exit_reason',
]


def parse_args():
    parser = argparse.ArgumentParser(
        description='Backtest daily stock signals from the SQLite stock_daily table.'
    )
    parser.add_argument('--db-path', default=STOCKING_DAILY_DB_PATH)
    parser.add_argument('--strategy', default='hammer_ma5', choices=['hammer_ma5'])
    parser.add_argument('--start-date', default=None, help='First signal date, e.g. 20250101')
    parser.add_argument('--end-date', default=None, help='Last exit date, e.g. 20260519')
    parser.add_argument('--hold-days', type=int, default=5, help='Holding bars after entry')
    parser.add_argument(
        '--cost-rate',
        type=float,
        default=0.001,
        help='One-way trading cost rate. 0.001 means 0.1%% per buy or sell.',
    )
    parser.add_argument('--max-codes', type=int, default=None, help='Limit codes for quick tests')
    parser.add_argument('--output', default=None, help='Trade CSV output path')
    parser.add_argument('--summary-output', default=None, help='Summary CSV output path')
    parser.add_argument('--no-progress', action='store_true')
    return parser.parse_args()


def normalize_date_arg(date_text, name):
    if date_text is None:
        return None
    date_text = str(date_text).strip()
    if len(date_text) != 8 or not date_text.isdigit():
        raise ValueError(f'{name} must use YYYYMMDD format: {date_text}')
    return date_text


def prepare_daily_df(df):
    if df.empty:
        return df
    df = df.copy()
    df['trade_date'] = df['trade_date'].astype(str)
    df = df.sort_values('trade_date').reset_index(drop=True)
    numeric_columns = [
        'open', 'high', 'low', 'close', 'pre_close',
        'change', 'pct_chg', 'vol', 'amount',
    ]
    for column in numeric_columns:
        df[column] = pd.to_numeric(df[column], errors='coerce')
    return df.dropna(subset=['open', 'high', 'low', 'close'])


def add_hammer_ma5_signals(df):
    df = df.copy()
    df['ma5'] = df['close'].rolling(window=5, min_periods=5).mean()

    candle_body = (df['close'] - df['open']).abs()
    candle_top = pd.concat([df['open'], df['close']], axis=1).max(axis=1)
    candle_bottom = pd.concat([df['open'], df['close']], axis=1).min(axis=1)
    upper_shadow = df['high'] - candle_top
    lower_shadow = candle_bottom - df['low']

    hammer = (
        (lower_shadow > candle_body * 2)
        & (lower_shadow < candle_body * 4)
        & (upper_shadow < candle_body * 0.5)
    )
    df['buy_signal'] = hammer & df['ma5'].notna() & (df['close'] < df['ma5'])
    df['sell_signal'] = hammer & df['ma5'].notna() & (df['close'] > df['ma5'])
    return df


def get_read_start_date(start_date, warmup_days=160):
    if not start_date:
        return None
    start_dt = pd.to_datetime(start_date, format='%Y%m%d')
    return (start_dt - pd.Timedelta(days=warmup_days)).strftime('%Y%m%d')


def is_trade_in_window(signal_date, exit_date, start_date, end_date):
    if start_date and signal_date < start_date:
        return False
    if end_date and exit_date > end_date:
        return False
    return True


def calculate_net_return(entry_price, exit_price, cost_rate):
    buy_cost = entry_price * (1 + cost_rate)
    sell_value = exit_price * (1 - cost_rate)
    return sell_value / buy_cost - 1


def backtest_code(df, hold_days, cost_rate, start_date=None, end_date=None):
    if len(df) < hold_days + 1:
        return []

    df = add_hammer_ma5_signals(df)
    signal_indices = np.flatnonzero(df['buy_signal'].to_numpy())
    trades = []
    last_exit_idx = -1

    for signal_idx in signal_indices:
        if signal_idx <= last_exit_idx:
            continue

        entry_idx = signal_idx + 1
        exit_idx = entry_idx + hold_days - 1
        if exit_idx >= len(df):
            continue

        signal_row = df.iloc[signal_idx]
        entry_row = df.iloc[entry_idx]
        exit_row = df.iloc[exit_idx]

        if not is_trade_in_window(
            signal_row['trade_date'],
            exit_row['trade_date'],
            start_date,
            end_date,
        ):
            continue

        entry_price = entry_row['open']
        exit_price = exit_row['close']
        if entry_price <= 0 or exit_price <= 0:
            continue

        signal_dt = pd.to_datetime(signal_row['trade_date'], format='%Y%m%d')
        exit_dt = pd.to_datetime(exit_row['trade_date'], format='%Y%m%d')
        gross_return = exit_price / entry_price - 1
        net_return = calculate_net_return(entry_price, exit_price, cost_rate)

        trades.append({
            'ts_code': signal_row['ts_code'],
            'signal_date': signal_row['trade_date'],
            'entry_date': entry_row['trade_date'],
            'exit_date': exit_row['trade_date'],
            'holding_bars': hold_days,
            'holding_calendar_days': (exit_dt - signal_dt).days,
            'signal_close': signal_row['close'],
            'ma5': signal_row['ma5'],
            'entry_open': entry_price,
            'exit_close': exit_price,
            'gross_return': gross_return,
            'net_return': net_return,
            'pct_chg_at_signal': signal_row['pct_chg'],
            'vol_at_signal': signal_row['vol'],
            'amount_at_signal': signal_row['amount'],
            'exit_reason': f'hold_{hold_days}_bars',
        })
        last_exit_idx = exit_idx

    return trades


def summarize_trades(trades_df, strategy, hold_days, cost_rate, codes_scanned):
    summary = {
        'strategy': strategy,
        'hold_days': hold_days,
        'cost_rate': cost_rate,
        'codes_scanned': codes_scanned,
        'codes_with_trades': 0,
        'trades': 0,
        'win_rate': 0,
        'avg_return': 0,
        'median_return': 0,
        'p10_return': 0,
        'p90_return': 0,
        'best_return': 0,
        'worst_return': 0,
        'avg_win': 0,
        'avg_loss': 0,
        'payoff_ratio': 0,
        'profit_factor': 0,
        'sum_net_return': 0,
        'avg_holding_calendar_days': 0,
        'first_entry_date': '',
        'last_exit_date': '',
    }
    if trades_df.empty:
        return summary

    returns = trades_df['net_return']
    win_returns = returns.loc[returns > 0]
    loss_returns = returns.loc[returns < 0]
    gross_profit = win_returns.sum()
    gross_loss = loss_returns.sum()
    avg_win = win_returns.mean() if len(win_returns) else 0
    avg_loss = loss_returns.mean() if len(loss_returns) else 0
    summary.update({
        'codes_with_trades': trades_df['ts_code'].nunique(),
        'trades': len(trades_df),
        'win_rate': (returns > 0).mean(),
        'avg_return': returns.mean(),
        'median_return': returns.median(),
        'p10_return': returns.quantile(0.1),
        'p90_return': returns.quantile(0.9),
        'best_return': returns.max(),
        'worst_return': returns.min(),
        'avg_win': avg_win,
        'avg_loss': avg_loss,
        'payoff_ratio': avg_win / abs(avg_loss) if avg_loss else 0,
        'profit_factor': gross_profit / abs(gross_loss) if gross_loss else 0,
        'sum_net_return': returns.sum(),
        'avg_holding_calendar_days': trades_df['holding_calendar_days'].mean(),
        'first_entry_date': trades_df['entry_date'].min(),
        'last_exit_date': trades_df['exit_date'].max(),
    })
    return summary


def default_output_path(strategy, start_date, end_date, hold_days):
    start_text = start_date or 'all'
    end_text = end_date or 'latest'
    filename = f'{strategy}_{start_text}_{end_text}_hold{hold_days}_trades.csv'
    return os.path.join('.cache', 'backtests', filename)


def save_trades(trades_df, output_path):
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    trades_df.to_csv(output_path, index=False)


def default_summary_path(trades_output_path):
    if trades_output_path.endswith('_trades.csv'):
        return trades_output_path[:-len('_trades.csv')] + '_summary.csv'
    root, _ = os.path.splitext(trades_output_path)
    return f'{root}_summary.csv'


def save_summary(summary, output_path):
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    pd.DataFrame([summary]).to_csv(output_path, index=False)


def format_ratio(value):
    return f'{value * 100:.2f}%'


def print_summary(summary, trades_output_path, summary_output_path):
    print('backtest summary')
    print(f'strategy: {summary["strategy"]}')
    print(f'hold_days: {summary["hold_days"]}')
    print(f'cost_rate: {format_ratio(summary["cost_rate"])} one-way')
    print(f'codes_scanned: {summary["codes_scanned"]}')
    print(f'codes_with_trades: {summary["codes_with_trades"]}')
    print(f'trades: {summary["trades"]}')
    print(f'win_rate: {format_ratio(summary["win_rate"])}')
    print(f'avg_return: {format_ratio(summary["avg_return"])}')
    print(f'median_return: {format_ratio(summary["median_return"])}')
    print(f'p10_return: {format_ratio(summary["p10_return"])}')
    print(f'p90_return: {format_ratio(summary["p90_return"])}')
    print(f'best_return: {format_ratio(summary["best_return"])}')
    print(f'worst_return: {format_ratio(summary["worst_return"])}')
    print(f'avg_win: {format_ratio(summary["avg_win"])}')
    print(f'avg_loss: {format_ratio(summary["avg_loss"])}')
    print(f'payoff_ratio: {summary["payoff_ratio"]:.2f}')
    print(f'profit_factor: {summary["profit_factor"]:.2f}')
    print(f'sum_net_return: {format_ratio(summary["sum_net_return"])}')
    print(f'avg_holding_calendar_days: {summary["avg_holding_calendar_days"]:.2f}')
    print(f'entry_window: {summary["first_entry_date"]} -> {summary["last_exit_date"]}')
    print(f'trades_csv: {trades_output_path}')
    print(f'summary_csv: {summary_output_path}')


def main():
    args = parse_args()
    start_date = normalize_date_arg(args.start_date, '--start-date')
    end_date = normalize_date_arg(args.end_date, '--end-date')
    if args.hold_days < 1:
        raise ValueError('--hold-days must be >= 1')
    if args.cost_rate < 0:
        raise ValueError('--cost-rate must be >= 0')

    conn = connect_daily_db(args.db_path)
    read_start_date = get_read_start_date(start_date)
    codes = list_daily_codes(conn)
    if args.max_codes:
        codes = codes[:args.max_codes]

    all_trades = []
    iterator = codes if args.no_progress else tqdm(codes)
    for code in iterator:
        daily_df = prepare_daily_df(
            read_daily_for_code_between(conn, code, read_start_date, end_date)
        )
        all_trades.extend(
            backtest_code(
                daily_df,
                hold_days=args.hold_days,
                cost_rate=args.cost_rate,
                start_date=start_date,
                end_date=end_date,
            )
        )

    trades_df = pd.DataFrame(all_trades, columns=TRADE_COLUMNS)
    if not trades_df.empty:
        trades_df = trades_df.sort_values(['entry_date', 'ts_code']).reset_index(drop=True)

    output_path = args.output or default_output_path(
        args.strategy,
        start_date,
        end_date,
        args.hold_days,
    )
    save_trades(trades_df, output_path)
    summary = summarize_trades(
        trades_df,
        strategy=args.strategy,
        hold_days=args.hold_days,
        cost_rate=args.cost_rate,
        codes_scanned=len(codes),
    )
    summary_output_path = args.summary_output or default_summary_path(output_path)
    save_summary(summary, summary_output_path)
    print_summary(summary, output_path, summary_output_path)


if __name__ == '__main__':
    main()
