import os
import sys

from tqdm import tqdm

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from common.basic_info import STOCKING_DAILY_DB_PATH
from common.daily_store import connect_daily_db, list_daily_codes, read_daily_for_code

from analysis.mytt.MyTT import *

conn = connect_daily_db(STOCKING_DAILY_DB_PATH)
stock_codes = list_daily_codes(conn)

buy_codes = []
sell_codes = []
for code in tqdm(stock_codes):
    
    # if code == '000761':
    #     print(code)
    
    df = read_daily_for_code(conn, code)
    
    if df.empty:
        continue
    # ts_code,trade_date,open,high,low,close,pre_close,change,pct_chg,vol,amount
    CODE, DATE, OPEN, HIGH, LOW, CLOSE, PRE_CLOSE, CHANGE, PCT_CHG, VOL, AMOUNT = (
        df['ts_code'], df['trade_date'], df['open'], df['high'], df['low'], df['close'], df['pre_close'], 
        df['change'], df['pct_chg'], df['vol'],  df['amount'] 
    )
    
    DATE, OPEN, HIGH, LOW, CLOSE, PRE_CLOSE, CHANGE, PCT_CHG, VOL, AMOUNT = (
        DATE.values[::-1], OPEN.values[::-1], HIGH.values[::-1], LOW.values[::-1], CLOSE.values[::-1], PRE_CLOSE.values[::-1], 
        CHANGE.values[::-1], PCT_CHG.values[::-1], VOL.values[::-1], AMOUNT.values[::-1]
    )     
    
    # MA
    MA5 = MA(CLOSE,5)                                      
    MA10 = MA(CLOSE,10) 
    MA20 = MA(CLOSE,20) 
    MA60 = MA(CLOSE,60) 
    MA120 = MA(CLOSE,120)
    
    # K-Line Pattern
    RANGE = HIGH - LOW
    K_BODY = abs(CLOSE - OPEN)
    UPPER_SHADOW = HIGH - MAX(OPEN,CLOSE)
    LOWER_SHADOW = MIN(OPEN,CLOSE) - LOW
    
    HAMMER = (LOWER_SHADOW > K_BODY * 2) & (LOWER_SHADOW < K_BODY * 4) & (UPPER_SHADOW < K_BODY * 0.5)
    
    BUY_SIGNAL = HAMMER & (CLOSE < MA5) 
    # print(DATE[np.where(BUY_SIGNAL>0)])
    if BUY_SIGNAL[-1]:
        buy_codes.append(code)
    
    SELL_SIGNAL = HAMMER & (CLOSE > MA5) 
    # print(DATE[np.where(SELL_SIGNAL>0)])
    if SELL_SIGNAL[-1]:
        sell_codes.append(code)

print('>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>\nbuy_codes',buy_codes)
print('<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<\n')
print('sell_codes',sell_codes)

    

    
