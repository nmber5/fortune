import os
import sqlite3

import pandas as pd


DAILY_COLUMNS = [
    'ts_code', 'trade_date', 'open', 'high', 'low', 'close',
    'pre_close', 'change', 'pct_chg', 'vol', 'amount'
]
LEADING_MISSING_TOLERANCE_DAYS = 5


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
    conn.execute(
        '''
        CREATE TABLE IF NOT EXISTS stock_daily_sync_status (
            ts_code TEXT PRIMARY KEY,
            checked_trade_date TEXT NOT NULL,
            row_count INTEGER NOT NULL,
            latest_trade_date TEXT,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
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


def read_daily_for_code_between(conn, ts_code, start_date=None, end_date=None):
    where_clauses = ['ts_code = ?']
    params = [ts_code]
    if start_date:
        where_clauses.append('trade_date >= ?')
        params.append(start_date)
    if end_date:
        where_clauses.append('trade_date <= ?')
        params.append(end_date)

    return pd.read_sql_query(
        f'''
        SELECT ts_code, trade_date, open, high, low, close,
               pre_close, change, pct_chg, vol, amount
        FROM stock_daily
        WHERE {' AND '.join(where_clauses)}
        ORDER BY trade_date DESC
        ''',
        conn,
        params=params,
    )


def read_daily_between(conn, start_date=None, end_date=None):
    where_clauses = []
    params = []
    if start_date:
        where_clauses.append('trade_date >= ?')
        params.append(start_date)
    if end_date:
        where_clauses.append('trade_date <= ?')
        params.append(end_date)

    where_sql = f'WHERE {" AND ".join(where_clauses)}' if where_clauses else ''
    return pd.read_sql_query(
        f'''
        SELECT ts_code, trade_date, open, high, low, close,
               pre_close, change, pct_chg, vol, amount
        FROM stock_daily
        {where_sql}
        ORDER BY ts_code, trade_date
        ''',
        conn,
        params=params,
    )


def list_daily_codes(conn):
    codes_df = pd.read_sql_query(
        'SELECT DISTINCT ts_code FROM stock_daily ORDER BY ts_code',
        conn,
    )
    return codes_df['ts_code'].tolist()


def list_known_trade_dates(conn, start_date, end_date):
    dates_df = pd.read_sql_query(
        '''
        SELECT DISTINCT trade_date
        FROM stock_daily
        WHERE trade_date BETWEEN ? AND ?
        ORDER BY trade_date
        ''',
        conn,
        params=(start_date, end_date),
    )
    return dates_df['trade_date'].tolist()


def get_latest_trade_date(conn, ts_code):
    row = conn.execute(
        'SELECT MAX(trade_date) FROM stock_daily WHERE ts_code = ?',
        (ts_code,),
    ).fetchone()
    return row[0] if row and row[0] else None


def get_daily_row_count(conn, ts_code):
    row = conn.execute(
        'SELECT COUNT(*) FROM stock_daily WHERE ts_code = ?',
        (ts_code,),
    ).fetchone()
    return row[0] if row else 0


def get_daily_sync_status(conn, ts_code):
    row = conn.execute(
        '''
        SELECT checked_trade_date, row_count, latest_trade_date
        FROM stock_daily_sync_status
        WHERE ts_code = ?
        ''',
        (ts_code,),
    ).fetchone()
    if not row:
        return None
    return {
        'checked_trade_date': row[0],
        'row_count': row[1],
        'latest_trade_date': row[2],
    }


def mark_daily_sync_checked(conn, ts_code, checked_trade_date):
    latest_trade_date = get_latest_trade_date(conn, ts_code)
    row_count = get_daily_row_count(conn, ts_code)
    with conn:
        conn.execute(
            '''
            INSERT INTO stock_daily_sync_status (
                ts_code, checked_trade_date, row_count, latest_trade_date, updated_at
            )
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(ts_code) DO UPDATE SET
                checked_trade_date = excluded.checked_trade_date,
                row_count = excluded.row_count,
                latest_trade_date = excluded.latest_trade_date,
                updated_at = CURRENT_TIMESTAMP
            ''',
            (ts_code, checked_trade_date, row_count, latest_trade_date),
        )


def find_daily_integrity_issues(
    conn,
    ts_code,
    expected_start_date,
    target_trade_date,
    expected_trade_dates=None,
    check_missing_dates=False,
):
    row = conn.execute(
        '''
        SELECT
            COUNT(*) AS row_count,
            MIN(trade_date) AS min_trade_date,
            MAX(trade_date) AS max_trade_date,
            SUM(CASE WHEN ts_code IS NULL OR trade_date IS NULL THEN 1 ELSE 0 END),
            SUM(CASE WHEN length(trade_date) != 8 OR trade_date GLOB '*[^0-9]*' THEN 1 ELSE 0 END),
            SUM(CASE WHEN open IS NULL OR high IS NULL OR low IS NULL OR close IS NULL
                          OR pre_close IS NULL OR change IS NULL OR pct_chg IS NULL
                          OR vol IS NULL OR amount IS NULL THEN 1 ELSE 0 END),
            SUM(CASE WHEN vol < 0 OR amount < 0 THEN 1 ELSE 0 END),
            SUM(CASE WHEN open <= 0 OR high <= 0 OR low <= 0 OR close <= 0
                          OR high < low OR open > high OR open < low
                          OR close > high OR close < low THEN 1 ELSE 0 END)
        FROM stock_daily
        WHERE ts_code = ?
          AND trade_date BETWEEN ? AND ?
        ''',
        (ts_code, expected_start_date, target_trade_date),
    ).fetchone()

    row_count = row[0] if row else 0
    if row_count == 0:
        return []

    issues = []
    min_trade_date = row[1]
    max_trade_date = row[2]
    if row[3]:
        issues.append(f'null key rows={row[3]}')
    if row[4]:
        issues.append(f'bad trade_date rows={row[4]}')
    if row[5]:
        issues.append(f'null value rows={row[5]}')
    if row[6]:
        issues.append(f'negative volume/amount rows={row[6]}')
    if row[7]:
        issues.append(f'bad price range rows={row[7]}')

    if expected_trade_dates:
        expected_dates = [
            trade_date
            for trade_date in expected_trade_dates
            if expected_start_date <= trade_date <= target_trade_date
        ]
        if expected_dates and min_trade_date > expected_dates[0]:
            missing_leading_dates = [
                trade_date for trade_date in expected_dates
                if trade_date < min_trade_date
            ]
            if check_missing_dates or len(missing_leading_dates) > LEADING_MISSING_TOLERANCE_DAYS:
                issues.append(
                    f'missing leading history dates={len(missing_leading_dates)} '
                    f'before {min_trade_date}'
                )

        if check_missing_dates and expected_dates:
            actual_dates = {
                trade_date
                for (trade_date,) in conn.execute(
                    '''
                    SELECT trade_date
                    FROM stock_daily
                    WHERE ts_code = ?
                      AND trade_date BETWEEN ? AND ?
                    ''',
                    (ts_code, expected_start_date, target_trade_date),
                )
            }
            missing_dates = [
                trade_date for trade_date in expected_dates
                if trade_date not in actual_dates
            ]
            if missing_dates:
                sample = ','.join(missing_dates[:5])
                issues.append(
                    f'missing known trade dates={len(missing_dates)} sample={sample}'
                )

    if min_trade_date and max_trade_date and min_trade_date > max_trade_date:
        issues.append('invalid date range')

    return issues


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
