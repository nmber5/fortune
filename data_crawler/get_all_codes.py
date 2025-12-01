
import os
import tushare as ts

from basic_info import ts_token, stocking_code_csv_path

my_token = ts_token
dst_csv_path = stocking_code_csv_path

ts.set_token(my_token)
pro = ts.pro_api()

data = pro.stock_basic(exchange='', list_status='L', fields='ts_code,symbol,name,area,industry,list_date')


if not os.path.exists(os.path.dirname(dst_csv_path)):
    os.makedirs(os.path.dirname(dst_csv_path))

data.to_csv(dst_csv_path)

