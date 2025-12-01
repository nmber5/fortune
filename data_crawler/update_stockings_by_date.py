import datetime
import os
import pandas as pd
import random
import time
from tqdm import tqdm
import tushare as ts

from basic_info import ts_token

my_token = ts_token
ts.set_token(my_token)
pro = ts.pro_api()

CURR_TIME = datetime.date.today().strftime('%y%m%d')
CURR_TIME = '20' + CURR_TIME
PRE_TIME = str(int(CURR_TIME[0:4]) - 2) + CURR_TIME[4:len(CURR_TIME)]

dst_dir = '.cache/by_date/stockings/%s' % CURR_TIME
if not os.path.exists(dst_dir):
    os.makedirs(dst_dir)
    
df = pro.trade_cal(exchange='SSE', is_open='1', 
                            start_date=PRE_TIME, 
                            end_date=CURR_TIME, 
                            fields='cal_date')    


