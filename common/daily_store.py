import os
import sqlite3

import pandas as pd


DAILY_COLUMNS = [
    'ts_code', 'trade_date', 'open', 'high', 'low', 'close',
    'pre_close', 'change', 'pct_chg', 'vol', 'amount'
]


def connect_daily_db(db_path):
    db_dir = os.path.dirname(db_path)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute('PRAGMA journal_mode=WAL')
    conn.execute('PRAGMA synchronous=NORMAL')
    ensure_daily_schema(conn)
    return conn


def ensure_daily_schema(conn):
    conn.execute(
        '''
        CREATE TABLE IF NOT EXISTS stock_daily (
            ts_code TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            open REAL,
            high REAL,
            low REAL,
            close REAL,
            pre_close REAL,
            change REAL,
            pct_chg REAL,
            vol REAL,
            amount REAL,
            PRIMARY KEY (ts_code, trade_date)
        )
        '''
    )
    conn.execute(
        '''
        CREATE INDEX IF NOT EXISTS idx_stock_daily_trade_date
        ON stock_daily (trade_date)
        '''
    )
    conn.commit()


def normalize_daily_df(daily_df):
    if daily_df is None or daily_df.empty:
        return pd.DataFrame(columns=DAILY_COLUMNS)

    daily_df = daily_df.copy()
    unnamed_columns = [col for col in daily_df.columns if str(col).startswith('Unnamed:')]
    if unnamed_columns:
        daily_df = daily_df.drop(columns=unnamed_columns)

    missing_columns = [col for col in DAILY_COLUMNS if col not in daily_df.columns]
    if missing_columns:
        raise ValueError(f'daily data missing columns: {missing_columns}')

    daily_df = daily_df[DAILY_COLUMNS]
    daily_df = daily_df.dropna(subset=['ts_code', 'trade_date'])
    daily_df['ts_code'] = daily_df['ts_code'].astype(str)
    daily_df['trade_date'] = daily_df['trade_date'].astype(str)
    daily_df = daily_df.drop_duplicates(subset=['ts_code', 'trade_date'], keep='first')
    return daily_df.sort_values(['ts_code', 'trade_date'], ascending=[True, False])


def read_daily_for_code(conn, ts_code):
    return pd.read_sql_query(
        '''
        SELECT ts_code, trade_date, open, high, low, close,
               pre_close, change, pct_chg, vol, amount
        FROM stock_daily
        WHERE ts_code = ?
        ORDER BY trade_date DESC
        ''',
        conn,
        params=(ts_code,),
    )


def list_daily_codes(conn):
    codes_df = pd.read_sql_query(
        'SELECT DISTINCT ts_code FROM stock_daily ORDER BY ts_code',
        conn,
    )
    return codes_df['ts_code'].tolist()


def get_latest_trade_date(conn, ts_code):
    row = conn.execute(
        'SELECT MAX(trade_date) FROM stock_daily WHERE ts_code = ?',
        (ts_code,),
    ).fetchone()
    return row[0] if row and row[0] else None


def upsert_daily(conn, daily_df, rebuild_codes=None):
    daily_df = normalize_daily_df(daily_df)
    if daily_df.empty:
        return 0

    with conn:
        if rebuild_codes:
            conn.executemany(
                'DELETE FROM stock_daily WHERE ts_code = ?',
                [(code,) for code in sorted(set(rebuild_codes))],
            )
        conn.executemany(
            '''
            INSERT INTO stock_daily (
                ts_code, trade_date, open, high, low, close,
                pre_close, change, pct_chg, vol, amount
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(ts_code, trade_date) DO UPDATE SET
                open = excluded.open,
                high = excluded.high,
                low = excluded.low,
                close = excluded.close,
                pre_close = excluded.pre_close,
                change = excluded.change,
                pct_chg = excluded.pct_chg,
                vol = excluded.vol,
                amount = excluded.amount
            ''',
            daily_df.itertuples(index=False, name=None),
        )
    return len(daily_df)
