import datetime
import os

TS_TOKEN = os.getenv('TUSHARE_TOKEN')

CURR_TIME = os.getenv('FORTUNE_TRADE_DATE', datetime.date.today().strftime('%Y%m%d'))
LOOKBACK_YEARS = int(os.getenv('FORTUNE_LOOKBACK_YEARS', '5'))
PRE_TIME = str(int(CURR_TIME[0:4]) - LOOKBACK_YEARS) + CURR_TIME[4:len(CURR_TIME)]
DAILY_ADJ = os.getenv('FORTUNE_DAILY_ADJ', 'qfq')

ROOT_DIR = os.getenv('FORTUNE_CACHE_DIR', '.cache')
STOCKING_CODE_CSV_PATH = os.path.join(ROOT_DIR, 'all_stockings.csv')
STOCKING_DAILY_DB_PATH = os.path.join(ROOT_DIR, 'stock_daily.sqlite')


def get_crawler_error_csv_path(trade_date):
    return os.path.join(ROOT_DIR, 'crawler_errors', f'daily_{trade_date}.csv')


def get_ts_pro():
    if not TS_TOKEN:
        raise RuntimeError('TUSHARE_TOKEN is not configured.')

    import tushare as ts

    return ts.pro_api(TS_TOKEN)
