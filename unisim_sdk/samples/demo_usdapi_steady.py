# Demo: usage of usdapi, usdops library

import sys, os, time
from pathlib import Path


# import api
from unisimconnect.usdapi import UniSimDesign
from unisimconnect.usdops import UsdProcessStream

# set case name/location
case_name = 'G-1.usc'
case_path = str(Path(f'{case_name}').resolve())

# print banner
print(60 * '-')
print(' Running Demo Case: demo_usdapi_steady.py')
print(60 * '-')

# create usd instance and open case
tic = time.perf_counter()

usdapp = None
use_remote = False
if use_remote:
    # define server location and credentials (invalid sample shown below)
    url = 'https://localhost' # <- replace with SimServer location
    credentials = ('email@domain.com', 'password', '1111-aa22-b3c4-de55-PER') # <- replace with valid credentials ('user-id', 'password', 'order-key')
    usdapp = UniSimDesign(case_path, visible=False, use_logger=True, use_remote=True, url=url, auth=credentials)
else:
    # else use local usd instance
    usdapp = UniSimDesign(case_path)

toc = time.perf_counter()
print(f'\nApp startup in: {toc - tic:0.4f} seconds')

# place main engine "on hold"
usdapp.solve_hold()

# get main feed stream
feed = usdapp.get_stream('SOUR GAS')
# get another feed stream, a different way
makeup = UsdProcessStream(usdapp.simcase, 'MAKEUP H2O')

# get current values
feedmolarflow = feed.molar_flow
feedcompnames = feed.component_names
feedcompnameslist = list(feedcompnames)
my_idx = feedcompnameslist.index('n-Butane') # 0-based

feedmolarfractions = feed.components_molar_fraction

for name, frac in zip(feedcompnames, feedmolarfractions):
    print(f'{name}: {frac:g}')

feed_stream_moniker = feed._actual.FullPath

feed_stream_compfrac_moniker = feed_stream_moniker + ':MoleFraction.501.[]'
feed_stream_compfrac_nbutane_moniker = feed_stream_moniker + ':MoleFraction.501.' + str(my_idx)

feed_stream_compfrac = usdapp.get_value_by_moniker(feed_stream_compfrac_moniker)
feed_stream_compfrac_list = list(feed_stream_compfrac)

feed_stream_compfrac_nbutane = usdapp.get_value_by_moniker(feed_stream_compfrac_nbutane_moniker)

# FIXME: property var case sensitivity in stream_summary vs usdprocessstream?
feedtemp = feed.temperature
makeuptemp = makeup.Temperature

# reset some values (must use values that are already in internal units)
feedmolarflow2 = 1000
makeuptemp2 = 25
feed.molar_flow = feedmolarflow2
makeup.Temperature = makeuptemp2
print(f'Change SG feed from {feedmolarflow:0.2f} to {feedmolarflow2:0.2f}')
print(f'Change MakeUp temperature from {makeuptemp:0.2f} to {makeuptemp2:0.2f}')

# initiate solve
tic = time.perf_counter()
usdapp.solve()
toc = time.perf_counter()

# get back status
is_solving = usdapp.is_solving()

# get raw status message (undocumented getter into C# side)
messages = usdapp.app.GetStatusMessages().Result

if not is_solving:
    print(f'USD finished solving in {toc - tic:0.4f} seconds')
    for s in messages:
        print(s)

# close case
usdapp.simcase.close()

# quit app
usdapp.quit()
