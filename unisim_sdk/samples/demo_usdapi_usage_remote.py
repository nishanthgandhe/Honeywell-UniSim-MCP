# Demo: basic non-functional example of how to use remote server

import time

# import api
from unisimconnect.usdapi import UniSimDesign

# print banner
print(60 * '-')
print(' Running Demo Case: demo_usdapi_usage_remote.py')
print(60 * '-')

# define server location and credentials
url = 'url-gateway' # <- replace with SimServer location
credentials = ('unisim-username@honeywell.com', 'password', 'order-key') # <- replace with credentials

# create usd instance and open case
tic = time.perf_counter()
usdapp = UniSimDesign(visible=False, use_logger=True, use_remote=True, url=url, auth=credentials)
toc = time.perf_counter()
print(f'\nApplication startup on remote in: {toc - tic:0.4f} seconds')
