# Demo: basic usage of usdapi library for optimization (non-eo)

import sys, os, time
from pathlib import Path


# import api
from unisimconnect.usdapi import UniSimDesign

# set case name/location
case_name = 'r-13optdox.usc'
case_path = str(Path(f'{case_name}').resolve())

# print banner
print(60 * '-')
print(' Running Demo Case: demo_usdapi_opt.py')
print(60 * '-')

# create usd instance and open case
tic = time.perf_counter()
usdapp = UniSimDesign(case_path)
toc = time.perf_counter()
print(f'\nApp startup in: {toc - tic:0.4f} seconds\n')

tic = time.perf_counter()
opt = usdapp.optimizer
print(f'Optimizer:  Setting to Nova')

opt.set_engine('Nova')

print('Optimizer Running', flush = True, end = '')
opt.execute()

while opt.is_running():
    print('.', flush = True, end = '')
    time.sleep(0.2)
print()

toc = time.perf_counter()
status = opt.status()
state = opt.is_running()

print(f'Optimizer took {toc - tic:0.4f} seconds to run')
print(f'Optimizer status: {status}')
print(f'Optimizer running: {state}')

# close case
usdapp.simcase.close()

# quit app
usdapp.quit()
