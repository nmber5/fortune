import tushare as ts

my_token = 'bc5153c37d121953050087ad01ac6d740167985c91c7519cd05403ec'

ts.set_token(my_token)

pro = ts.pro_api()

# df = pro.trade_cal(exchange='', start_date='20180901', end_date='20181001', fields='exchange,cal_date,is_open,pretrade_date', is_open='0')


# df = pro.query('trade_cal', exchange='', start_date='20180901', end_date='20181001', fields='exchange,cal_date,is_open,pretrade_date', is_open='0')


# df = ts.pro_bar(ts_code='000001.SZ', adj='qfq', start_date='20180101', end_date='20181011')
# print(df)

# data = pro.stock_basic(exchange='', list_status='L', fields='ts_code,symbol,name,area,industry,list_date')


df = pro.daily(ts_code='000001.SZ',  adj='qfq', start_date='20241126', end_date='20251126')

pass