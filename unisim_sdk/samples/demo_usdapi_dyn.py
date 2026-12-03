# Demo: usage of usdapi, usdops library, usd integrator

import sys, os, time
from pathlib import Path


# import api
from unisimconnect.usdapi import UniSimDesign
from unisimconnect.usdops import UsdCompressOp as UsdCompressor
from unisimconnect.usdops import UsdProcessStream

# set case name/location
case_name = 'comploop.usc'
case_path = str(Path(f'{case_name}').resolve())

# print banner
print(60 * '-')
print(' Running Demo Case: demo_usdapi_dyn.py')
print(60 * '-')

# create usd instance and open case
tic = time.perf_counter()

usdapp = None
use_remote = False
if use_remote:
    # define server location and credentials (invalid sample shown below)
    url = 'https://localhost' # <- replace with SimServer location
    credentials = ('email@domain.com', 'password', '1111-aa22-b3c4-de55-PER') # <- replace with valid credentials ('user-id', 'password', 'order-key')
    usdapp = UniSimDesign(case_path=case_path, visible=False, use_logger=True, use_remote=True, url=url, auth=credentials)
else:
    # else use local usd instance
    usdapp = UniSimDesign(case_path)

toc = time.perf_counter()
print(f'\nApp startup in: {toc - tic:0.4f} seconds')

# place main engine "on hold"
usdapp.solve_hold()

# get reference to USD dynamic engine (integrator) for the currently opened case
dynamicengine = usdapp.simcase.integrator

# stop integrator if in auto mode (0) and its running, this shouldn't happen
mymode = dynamicengine.get_mode()
if mymode == 0 and dynamicengine.is_integrating():
    dynamicengine.freeze()

# get a reference to objects 'K-100' and 'stream 4' for currently opened case
k100 = UsdCompressor(usdapp.simcase, 'K-100')
strm4 = UsdProcessStream(usdapp.simcase, '4')

# get current compressor speed and temperature of stream 4
speed = k100.CompressorSpeed
inits4temp = strm4.Temperature
print(f'Initial Stream 4 Temperature: {inits4temp:0.2f} deg.C')
print(f'Initial Compressor Speed: {speed:0.2f} rpm')

# change compressor speed spec
newspeed = speed * 0.95
k100.CompressorSpeed = newspeed
print(f'Step in Compressor Speed to: {newspeed:0.2f} rpm')

# set simulation timespan, in seconds
timespan = 2000.0
# set the given timespan
dynamicengine.set_run_timespan(timespan)
# run the integrator (this will take engine "off hold")
dynamicengine.runwait()

# get stream 4 temperature after simulation timespan
finals4temp = strm4.Temperature
print(f'Final Stream 4 Temperature after {timespan} secs: {finals4temp:0.2f} deg.C')

# close case
usdapp.simcase.close()

# quit app
usdapp.quit()
