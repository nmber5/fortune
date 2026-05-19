import os
import glob
from tqdm import tqdm
import pandas as pd

from common.basic_info import STOCKING_TRADE_CSVS_BY_CODE_DIR

from mytt.MyTT import *

stocking_trade_csvs_by_code_dir = STOCKING_TRADE_CSVS_BY_CODE_DIR

# stocking_trade_csvs_by_code_dir = '.cache/by_code/stockings/20251201'

stock_csv_paths = sorted(glob.glob(os.path.join(stocking_trade_csvs_by_code_dir, '*.csv')))

buy_codes = []
sell_codes = []
for stock_csv_path in tqdm(stock_csv_paths):
    code = os.path.basename(stock_csv_path).split('.')[0]
    
    # if code == '000761':
    #     print(code)
    
    df = pd.read_csv(stock_csv_path)
    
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

    

    
