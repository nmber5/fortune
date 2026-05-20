import argparse
import itertools
import os
import sys

import numpy as np
import pandas as pd
from tqdm import tqdm

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from analysis.backtest import (
    calculate_net_return,
    format_ratio,
    normalize_date_arg,
    prepare_daily_df,
)
from common.basic_info import STOCKING_DAILY_DB_PATH
from common.daily_store import connect_daily_db, list_daily_codes, read_daily_for_code_between


SUPPORTED_STRATEGIES = [
    'momentum_120_20',
    'high_52w',
    'trend_ma',
    'donchian_20',
    'donchian_55',
    'reversal_5d',
    'pullback_uptrend',
    'hammer_ma5',
]

CANDIDATE_COLUMNS = [
    'strategy', 'ts_code', 'signal_date', 'entry_date', 'exit_date',
    'entry_open', 'exit_close', 'net_return', 'gross_return',
    'strategy_score', 'entry_gap', 'signal_close', 'ma5', 'ma20',
    'ma60', 'ma120', 'dist_ma5', 'dist_ma20', 'dist_ma60',
    'dist_ma120', 'ma20_slope5', 'near_high_252', 'ret5', 'ret20', 'ret60', 'ret120_20',
    'rsi14', 'lower_shadow_ratio', 'upper_shadow_ratio',
    'vol_ratio20', 'amount_ratio20', 'pct_chg_at_signal',
    'vol_at_signal', 'amount_at_signal',
]

PORTFOLIO_SUMMARY_COLUMNS = [
    'config_id', 'strategy', 'total_return', 'annual_return', 'max_drawdown',
    'calmar', 'final_equity', 'trades', 'win_rate', 'profit_factor',
    'avg_trade_return', 'median_trade_return', 'avg_positions',
    'exposure', 'max_positions_used', 'first_trade_date', 'last_trade_date',
    'hold_days', 'max_positions', 'position_pct', 'rank_by',
    'min_amount', 'max_entry_gap',
]

RANK_DESCENDING = {
    'strategy_score': True,
    'amount_at_signal': True,
    'near_high_252': True,
    'ret20': True,
    'ret60': True,
    'ret120_20': True,
    'lower_shadow_ratio': True,
    'pct_chg_at_signal': False,
    'ret5': False,
}


def parse_csv_arg(value, cast=str):
    return [cast(item.strip()) for item in str(value).split(',') if item.strip()]


def parse_args():
    parser = argparse.ArgumentParser(
        description='Optimize daily-K stock selection strategies with portfolio backtests.'
    )
    parser.add_argument('--db-path', default=STOCKING_DAILY_DB_PATH)
    parser.add_argument('--start-date', default='20250101')
    parser.add_argument('--end-date', default=None)
    parser.add_argument('--initial-cash', type=float, default=1000000)
    parser.add_argument('--cost-rate', type=float, default=0.001)
    parser.add_argument(
        '--strategies',
        default='momentum_120_20,high_52w,reversal_5d,pullback_uptrend,hammer_ma5',
    )
    parser.add_argument('--hold-days-grid', default='3,5,10,20')
    parser.add_argument('--max-positions-grid', default='5,10,20')
    parser.add_argument('--position-pct-grid', default='0')
    parser.add_argument('--rank-by-grid', default='strategy_score')
    parser.add_argument('--min-amount-grid', default='100000')
    parser.add_argument('--max-entry-gap', type=float, default=0.095)
    parser.add_argument('--min-trades', type=int, default=30)
    parser.add_argument('--warmup-days', type=int, default=380)
    parser.add_argument(
        '--strategy-batch-size',
        type=int,
        default=2,
        help='Strategies scanned per DB pass. Use 1 to save memory, 0 to scan all strategies once.',
    )
    parser.add_argument('--max-codes', type=int, default=None)
    parser.add_argument('--top-n', type=int, default=20)
    parser.add_argument('--output-dir', default='.cache/backtests')
    parser.add_argument('--no-progress', action='store_true')
    return parser.parse_args()


def get_read_start_date(start_date, warmup_days):
    if not start_date:
        return None
    start_dt = pd.to_datetime(start_date, format='%Y%m%d')
    return (start_dt - pd.Timedelta(days=warmup_days)).strftime('%Y%m%d')


def add_features(df):
    df = df.copy()
    df['ma5'] = df['close'].rolling(window=5, min_periods=5).mean()
    df['ma10'] = df['close'].rolling(window=10, min_periods=10).mean()
    df['ma20'] = df['close'].rolling(window=20, min_periods=20).mean()
    df['ma60'] = df['close'].rolling(window=60, min_periods=60).mean()
    df['ma120'] = df['close'].rolling(window=120, min_periods=120).mean()
    df['amount_ma20'] = df['amount'].rolling(window=20, min_periods=20).mean()
    df['vol_ma20'] = df['vol'].rolling(window=20, min_periods=20).mean()

    df['ret5'] = df['close'] / df['close'].shift(5) - 1
    df['ret10'] = df['close'] / df['close'].shift(10) - 1
    df['ret20'] = df['close'] / df['close'].shift(20) - 1
    df['ret60'] = df['close'] / df['close'].shift(60) - 1
    df['ret120_20'] = df['close'].shift(20) / df['close'].shift(120) - 1

    df['dist_ma5'] = df['close'] / df['ma5'] - 1
    df['dist_ma20'] = df['close'] / df['ma20'] - 1
    df['dist_ma60'] = df['close'] / df['ma60'] - 1
    df['dist_ma120'] = df['close'] / df['ma120'] - 1
    df['ma20_slope5'] = df['ma20'] / df['ma20'].shift(5) - 1

    high252 = df['high'].rolling(window=252, min_periods=120).max()
    df['near_high_252'] = df['close'] / high252
    df['prev_high20'] = df['high'].rolling(window=20, min_periods=20).max().shift(1)
    df['prev_high55'] = df['high'].rolling(window=55, min_periods=55).max().shift(1)

    delta = df['close'].diff()
    gain = delta.clip(lower=0).rolling(window=14, min_periods=14).mean()
    loss = (-delta.clip(upper=0)).rolling(window=14, min_periods=14).mean()
    rs = gain / loss.replace(0, np.nan)
    df['rsi14'] = 100 - 100 / (1 + rs)

    candle_body = (df['close'] - df['open']).abs()
    body_base = candle_body.mask(candle_body == 0, np.nan)
    candle_top = pd.concat([df['open'], df['close']], axis=1).max(axis=1)
    candle_bottom = pd.concat([df['open'], df['close']], axis=1).min(axis=1)
    df['upper_shadow_ratio'] = (df['high'] - candle_top) / body_base
    df['lower_shadow_ratio'] = (candle_bottom - df['low']) / body_base
    df['vol_ratio20'] = df['vol'] / df['vol_ma20']
    df['amount_ratio20'] = df['amount'] / df['amount_ma20']
    return df


def strategy_mask_and_score(df, strategy):
    if strategy == 'momentum_120_20':
        mask = (
            (df['ret120_20'] > 0.10)
            & (df['close'] > df['ma60'])
            & (df['amount_ratio20'] > 0.8)
        )
        score = df['ret120_20'] + df['ret60'].fillna(0) * 0.25 + df['near_high_252'].fillna(0) * 0.1
    elif strategy == 'high_52w':
        mask = (
            (df['near_high_252'] >= 0.92)
            & (df['ret60'] > 0)
            & (df['close'] > df['ma60'])
        )
        score = df['near_high_252'] + df['ret60'].fillna(0) * 0.25
    elif strategy == 'trend_ma':
        mask = (
            (df['close'] > df['ma20'])
            & (df['ma20'] > df['ma60'])
            & (df['ma60'] > df['ma120'])
            & (df['ma20_slope5'] > 0)
        )
        score = df['dist_ma120'].fillna(0) + df['ma20_slope5'].fillna(0) * 5 + df['ret20'].fillna(0)
    elif strategy == 'donchian_20':
        mask = (
            (df['close'] > df['prev_high20'])
            & (df['amount_ratio20'] > 1)
            & (df['close'] > df['ma60'])
        )
        score = df['close'] / df['prev_high20'] - 1 + df['amount_ratio20'].fillna(1).clip(upper=3) * 0.05
    elif strategy == 'donchian_55':
        mask = (
            (df['close'] > df['prev_high55'])
            & (df['amount_ratio20'] > 1)
            & (df['close'] > df['ma60'])
        )
        score = df['close'] / df['prev_high55'] - 1 + df['ret20'].fillna(0) * 0.25
    elif strategy == 'reversal_5d':
        mask = (
            (df['ret5'] < -0.06)
            & (df['rsi14'] < 40)
            & ((df['lower_shadow_ratio'] > 1.2) | (df['pct_chg'] < -3))
            & (df['amount_ratio20'] > 0.7)
        )
        score = -df['ret5'].fillna(0) + (40 - df['rsi14']).fillna(0) / 100 + df['lower_shadow_ratio'].fillna(0) * 0.03
    elif strategy == 'pullback_uptrend':
        mask = (
            (df['close'] > df['ma60'])
            & (df['ma20'] > df['ma60'])
            & (df['ma20_slope5'] > 0)
            & (df['ret5'] < 0)
            & (df['dist_ma20'] > -0.08)
            & (df['rsi14'].between(35, 60))
        )
        score = -df['ret5'].fillna(0) + df['ma20_slope5'].fillna(0) * 4 + df['amount_ratio20'].fillna(1).clip(upper=3) * 0.05
    elif strategy == 'hammer_ma5':
        mask = (
            (df['lower_shadow_ratio'] > 2)
            & (df['lower_shadow_ratio'] < 4)
            & (df['upper_shadow_ratio'] < 0.5)
            & (df['close'] < df['ma5'])
        )
        score = df['lower_shadow_ratio'].fillna(0) - df['upper_shadow_ratio'].fillna(0) - df['ret5'].fillna(0) * 5
    else:
        raise ValueError(f'unknown strategy: {strategy}')

    return mask.fillna(False), score


def build_candidate_records(
    df,
    strategy,
    hold_days,
    cost_rate,
    start_date,
    end_date,
    min_signal_amount,
    max_entry_gap,
):
    mask, score = strategy_mask_and_score(df, strategy)
    signal_indices = np.flatnonzero(mask.to_numpy())
    records = []
    for signal_idx in signal_indices:
        entry_idx = signal_idx + 1
        exit_idx = entry_idx + hold_days - 1
        if exit_idx >= len(df):
            continue

        signal_row = df.iloc[signal_idx]
        entry_row = df.iloc[entry_idx]
        exit_row = df.iloc[exit_idx]
        if start_date and signal_row['trade_date'] < start_date:
            continue
        if end_date and exit_row['trade_date'] > end_date:
            continue
        if signal_row['amount'] < min_signal_amount:
            continue

        entry_price = entry_row['open']
        exit_price = exit_row['close']
        if entry_price <= 0 or exit_price <= 0:
            continue
        entry_gap = entry_price / signal_row['close'] - 1
        if max_entry_gap is not None and entry_gap > max_entry_gap:
            continue

        records.append({
            'strategy': strategy,
            'ts_code': signal_row['ts_code'],
            'signal_date': signal_row['trade_date'],
            'entry_date': entry_row['trade_date'],
            'exit_date': exit_row['trade_date'],
            'entry_open': entry_price,
            'exit_close': exit_price,
            'net_return': calculate_net_return(entry_price, exit_price, cost_rate),
            'gross_return': exit_price / entry_price - 1,
            'strategy_score': score.iloc[signal_idx],
            'entry_gap': entry_gap,
            'signal_close': signal_row['close'],
            'ma5': signal_row['ma5'],
            'ma20': signal_row['ma20'],
            'ma60': signal_row['ma60'],
            'ma120': signal_row['ma120'],
            'dist_ma5': signal_row['dist_ma5'],
            'dist_ma20': signal_row['dist_ma20'],
            'dist_ma60': signal_row['dist_ma60'],
            'dist_ma120': signal_row['dist_ma120'],
            'ma20_slope5': signal_row['ma20_slope5'],
            'near_high_252': signal_row['near_high_252'],
            'ret5': signal_row['ret5'],
            'ret20': signal_row['ret20'],
            'ret60': signal_row['ret60'],
            'ret120_20': signal_row['ret120_20'],
            'rsi14': signal_row['rsi14'],
            'lower_shadow_ratio': signal_row['lower_shadow_ratio'],
            'upper_shadow_ratio': signal_row['upper_shadow_ratio'],
            'vol_ratio20': signal_row['vol_ratio20'],
            'amount_ratio20': signal_row['amount_ratio20'],
            'pct_chg_at_signal': signal_row['pct_chg'],
            'vol_at_signal': signal_row['vol'],
            'amount_at_signal': signal_row['amount'],
        })
    return records


def generate_candidate_cache(
    conn,
    codes,
    strategies,
    hold_days_values,
    cost_rate,
    start_date,
    end_date,
    warmup_days,
    min_signal_amount,
    max_entry_gap,
    no_progress,
):
    read_start_date = get_read_start_date(start_date, warmup_days)
    records_by_key = {
        (strategy, hold_days): []
        for strategy in strategies
        for hold_days in hold_days_values
    }
    iterator = codes if no_progress else tqdm(codes, desc='build candidates')
    for code in iterator:
        daily_df = prepare_daily_df(
            read_daily_for_code_between(conn, code, read_start_date, end_date)
        )
        if daily_df.empty:
            continue
        daily_df = add_features(daily_df)
        for strategy in strategies:
            for hold_days in hold_days_values:
                records_by_key[(strategy, hold_days)].extend(
                    build_candidate_records(
                        daily_df,
                        strategy=strategy,
                        hold_days=hold_days,
                        cost_rate=cost_rate,
                        start_date=start_date,
                        end_date=end_date,
                        min_signal_amount=min_signal_amount,
                        max_entry_gap=max_entry_gap,
                    )
                )

    return {
        key: pd.DataFrame(records, columns=CANDIDATE_COLUMNS)
        for key, records in records_by_key.items()
    }


def filter_candidates(candidates, min_amount, max_entry_gap):
    if candidates.empty:
        return candidates
    filtered = candidates.loc[candidates['amount_at_signal'] >= min_amount].copy()
    if max_entry_gap is not None:
        filtered = filtered.loc[filtered['entry_gap'] <= max_entry_gap]
    return filtered.dropna(subset=['entry_date', 'exit_date', 'net_return', 'strategy_score'])


def sort_daily_candidates(candidates, rank_by):
    ascending = not RANK_DESCENDING[rank_by]
    return candidates.sort_values(
        ['entry_date', rank_by, 'amount_at_signal'],
        ascending=[True, ascending, False],
    )


def build_equity_curve(rows):
    if not rows:
        return pd.DataFrame(columns=['date', 'equity', 'cash', 'positions'])
    return pd.DataFrame(rows).sort_values('date').reset_index(drop=True)


def max_drawdown(equity_series):
    if equity_series.empty:
        return 0
    peak = equity_series.cummax()
    drawdown = equity_series / peak - 1
    return drawdown.min()


def annual_return(total_return, first_date, last_date):
    if not first_date or not last_date or first_date >= last_date:
        return 0
    days = (pd.to_datetime(last_date) - pd.to_datetime(first_date)).days
    if days <= 0 or total_return <= -1:
        return 0
    return (1 + total_return) ** (365 / days) - 1


def simulate_portfolio(
    candidates,
    initial_cash,
    max_positions,
    position_pct,
    rank_by,
):
    if candidates.empty:
        return {}, pd.DataFrame(), pd.DataFrame()

    candidates = sort_daily_candidates(candidates, rank_by)
    entries_by_date = {
        date: daily_df
        for date, daily_df in candidates.groupby('entry_date', sort=True)
    }
    event_dates = sorted(set(candidates['entry_date']) | set(candidates['exit_date']))

    cash = initial_cash
    positions = []
    closed_trades = []
    equity_rows = []

    for event_date in event_dates:
        still_open = []
        for position in positions:
            if position['exit_date'] <= event_date:
                exit_value = position['capital'] * (1 + position['net_return'])
                cash += exit_value
                closed = position.copy()
                closed['exit_value'] = exit_value
                closed['trade_pnl'] = exit_value - position['capital']
                closed_trades.append(closed)
            else:
                still_open.append(position)
        positions = still_open

        daily_candidates = entries_by_date.get(event_date)
        if daily_candidates is not None:
            held_codes = {position['ts_code'] for position in positions}
            slots = max_positions - len(positions)
            selected = daily_candidates.loc[~daily_candidates['ts_code'].isin(held_codes)].head(slots)
            for _, row in selected.iterrows():
                if len(positions) >= max_positions or cash <= 0:
                    break
                equity_before_entry = cash + sum(position['capital'] for position in positions)
                target_capital = (
                    equity_before_entry * position_pct
                    if position_pct > 0
                    else equity_before_entry / max_positions
                )
                capital = min(target_capital, cash)
                if capital <= 0:
                    break
                cash -= capital
                positions.append({
                    'strategy': row['strategy'],
                    'ts_code': row['ts_code'],
                    'signal_date': row['signal_date'],
                    'entry_date': row['entry_date'],
                    'exit_date': row['exit_date'],
                    'capital': capital,
                    'net_return': row['net_return'],
                    'gross_return': row['gross_return'],
                    'rank_score': row[rank_by],
                    'strategy_score': row['strategy_score'],
                    'amount_at_signal': row['amount_at_signal'],
                    'pct_chg_at_signal': row['pct_chg_at_signal'],
                    'ret5': row['ret5'],
                    'ret20': row['ret20'],
                    'ret60': row['ret60'],
                    'ret120_20': row['ret120_20'],
                    'near_high_252': row['near_high_252'],
                })

        equity = cash + sum(position['capital'] for position in positions)
        equity_rows.append({
            'date': event_date,
            'equity': equity,
            'cash': cash,
            'positions': len(positions),
        })

    equity_curve = build_equity_curve(equity_rows)
    trades_df = pd.DataFrame(closed_trades)
    final_equity = equity_curve['equity'].iloc[-1] if not equity_curve.empty else initial_cash
    returns = trades_df['net_return'] if not trades_df.empty else pd.Series(dtype=float)
    win_returns = returns.loc[returns > 0]
    loss_returns = returns.loc[returns < 0]
    gross_profit = win_returns.sum()
    gross_loss = loss_returns.sum()
    first_date = equity_curve['date'].min() if not equity_curve.empty else ''
    last_date = equity_curve['date'].max() if not equity_curve.empty else ''
    total_return = final_equity / initial_cash - 1
    max_dd = max_drawdown(equity_curve['equity']) if not equity_curve.empty else 0
    ann_return = annual_return(total_return, first_date, last_date)

    summary = {
        'total_return': total_return,
        'annual_return': ann_return,
        'max_drawdown': max_dd,
        'calmar': ann_return / abs(max_dd) if max_dd < 0 else 0,
        'final_equity': final_equity,
        'trades': len(trades_df),
        'win_rate': (returns > 0).mean() if len(returns) else 0,
        'profit_factor': gross_profit / abs(gross_loss) if gross_loss else 0,
        'avg_trade_return': returns.mean() if len(returns) else 0,
        'median_trade_return': returns.median() if len(returns) else 0,
        'avg_positions': equity_curve['positions'].mean() if not equity_curve.empty else 0,
        'exposure': (
            equity_curve['positions'].mean() / max_positions
            if not equity_curve.empty and max_positions else 0
        ),
        'max_positions_used': equity_curve['positions'].max() if not equity_curve.empty else 0,
        'first_trade_date': first_date,
        'last_trade_date': last_date,
    }
    return summary, equity_curve, trades_df


def config_grid(args):
    strategies = parse_csv_arg(args.strategies, str)
    unknown_strategies = sorted(set(strategies) - set(SUPPORTED_STRATEGIES))
    if unknown_strategies:
        raise ValueError(f'unknown strategies: {unknown_strategies}')

    rank_by_values = parse_csv_arg(args.rank_by_grid, str)
    unknown_ranks = sorted(set(rank_by_values) - set(RANK_DESCENDING))
    if unknown_ranks:
        raise ValueError(f'unknown rank_by values: {unknown_ranks}')

    return list(itertools.product(
        strategies,
        parse_csv_arg(args.hold_days_grid, int),
        parse_csv_arg(args.max_positions_grid, int),
        parse_csv_arg(args.position_pct_grid, float),
        rank_by_values,
        parse_csv_arg(args.min_amount_grid, float),
    ))


def strategy_batches(grid, batch_size):
    strategies = list(dict.fromkeys(config[0] for config in grid))
    if batch_size <= 0:
        batch_size = len(strategies) or 1

    for start_idx in range(0, len(strategies), batch_size):
        batch = strategies[start_idx:start_idx + batch_size]
        batch_set = set(batch)
        configs = [config for config in grid if config[0] in batch_set]
        yield batch, configs


def make_config_id(strategy, hold_days, max_positions, position_pct, rank_by, min_amount):
    position_text = 'eq' if position_pct <= 0 else f'p{position_pct:g}'
    min_amount_text = f'a{int(min_amount)}'
    return f'{strategy}_h{hold_days}_m{max_positions}_{position_text}_{rank_by}_{min_amount_text}'


def save_outputs(output_dir, config_id, equity_curve, trades_df, summary_df):
    os.makedirs(output_dir, exist_ok=True)
    equity_path = os.path.join(output_dir, f'{config_id}_equity.csv')
    trades_path = os.path.join(output_dir, f'{config_id}_portfolio_trades.csv')
    summary_path = os.path.join(output_dir, 'portfolio_optimization_summary.csv')
    equity_curve.to_csv(equity_path, index=False)
    trades_df.to_csv(trades_path, index=False)
    summary_df.to_csv(summary_path, index=False)
    return summary_path, equity_path, trades_path


def print_top_configs(summary_df, top_n):
    if summary_df.empty:
        print('no portfolio result')
        return

    display_columns = [
        'config_id', 'total_return', 'annual_return', 'max_drawdown',
        'calmar', 'trades', 'win_rate', 'profit_factor', 'avg_positions',
    ]
    print('top portfolio configs')
    print(summary_df[display_columns].head(top_n).to_string(index=False))

    best = summary_df.iloc[0]
    print('\nbest config')
    print(f'config_id: {best["config_id"]}')
    print(f'total_return: {format_ratio(best["total_return"])}')
    print(f'annual_return: {format_ratio(best["annual_return"])}')
    print(f'max_drawdown: {format_ratio(best["max_drawdown"])}')
    print(f'calmar: {best["calmar"]:.2f}')
    print(f'trades: {int(best["trades"])}')
    print(f'win_rate: {format_ratio(best["win_rate"])}')
    print(f'profit_factor: {best["profit_factor"]:.2f}')


def main():
    args = parse_args()
    start_date = normalize_date_arg(args.start_date, '--start-date')
    end_date = normalize_date_arg(args.end_date, '--end-date')
    conn = connect_daily_db(args.db_path)
    codes = list_daily_codes(conn)
    if args.max_codes:
        codes = codes[:args.max_codes]

    grid = config_grid(args)
    min_amount_values = [item[5] for item in grid]
    min_signal_amount = min(min_amount_values) if min_amount_values else 0

    summaries = []
    best_result = None
    batches = list(strategy_batches(grid, args.strategy_batch_size))
    batch_iterator = (
        batches
        if args.no_progress
        else tqdm(batches, desc='strategy batches')
    )
    for strategies, configs in batch_iterator:
        hold_days_values = sorted({config[1] for config in configs})
        candidate_cache = generate_candidate_cache(
            conn,
            codes,
            strategies=strategies,
            hold_days_values=hold_days_values,
            cost_rate=args.cost_rate,
            start_date=start_date,
            end_date=end_date,
            warmup_days=args.warmup_days,
            min_signal_amount=min_signal_amount,
            max_entry_gap=args.max_entry_gap,
            no_progress=True,
        )
        for strategy, hold_days, max_positions, position_pct, rank_by, min_amount in configs:
            base_candidates = candidate_cache[(strategy, hold_days)]
            config_id = make_config_id(
                strategy,
                hold_days,
                max_positions,
                position_pct,
                rank_by,
                min_amount,
            )
            candidates = filter_candidates(
                base_candidates,
                min_amount=min_amount,
                max_entry_gap=args.max_entry_gap,
            )
            summary, equity_curve, trades_df = simulate_portfolio(
                candidates,
                initial_cash=args.initial_cash,
                max_positions=max_positions,
                position_pct=position_pct,
                rank_by=rank_by,
            )
            summary.update({
                'config_id': config_id,
                'strategy': strategy,
                'hold_days': hold_days,
                'max_positions': max_positions,
                'position_pct': position_pct,
                'rank_by': rank_by,
                'min_amount': min_amount,
                'max_entry_gap': args.max_entry_gap,
            })
            summaries.append(summary)

            enough_trades = summary.get('trades', 0) >= args.min_trades
            if enough_trades and (
                best_result is None
                or summary['calmar'] > best_result[0]['calmar']
                or (
                    summary['calmar'] == best_result[0]['calmar']
                    and summary['annual_return'] > best_result[0]['annual_return']
                )
            ):
                best_result = (summary, equity_curve, trades_df)

    summary_df = pd.DataFrame(summaries, columns=PORTFOLIO_SUMMARY_COLUMNS)
    if not summary_df.empty:
        summary_df = summary_df.sort_values(
            ['calmar', 'annual_return', 'profit_factor', 'trades'],
            ascending=[False, False, False, False],
        ).reset_index(drop=True)

    if best_result:
        best_summary, best_equity_curve, best_trades_df = best_result
        summary_path, equity_path, trades_path = save_outputs(
            args.output_dir,
            best_summary['config_id'],
            best_equity_curve,
            best_trades_df,
            summary_df,
        )
        print_top_configs(summary_df, args.top_n)
        print(f'\nsummary_csv: {summary_path}')
        print(f'best_equity_csv: {equity_path}')
        print(f'best_trades_csv: {trades_path}')
    else:
        os.makedirs(args.output_dir, exist_ok=True)
        summary_path = os.path.join(args.output_dir, 'portfolio_optimization_summary.csv')
        summary_df.to_csv(summary_path, index=False)
        print_top_configs(summary_df, args.top_n)
        print(f'\nsummary_csv: {summary_path}')


if __name__ == '__main__':
    main()
